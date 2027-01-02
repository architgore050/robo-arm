"""PyBullet DIRECT scene: Franka Panda, rigid-body tabletop, and virtual RGB-D camera."""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

from .camera import BulletCamera
from .constants import (
    COLORS,
    CUBE_SIDE_M,
    TABLE_Z_M,
    WORKSPACE_HEIGHT_CM,
    WORKSPACE_MAX_Z_CM,
    WORKSPACE_ORIGIN_M,
    WORKSPACE_WIDTH_CM,
)
from .state import ObjectState, SimState
from .types import Action, ActionResult


def _orientation_error_deg(actual, commanded) -> float:
    """Angle in degrees ([0, 180]) between two xyzw quaternions.

    Both inputs are normalized first (#132): a purely scaled quaternion has
    the same direction, so forgiving scale recovers the true angle (a 0.5x
    60-degree quaternion previously read 128.7 degrees, a 2x one a silent
    0.0) while a direction-changing composition bug still surfaces as a
    real orientation error. Normalization divides by the max-abs component
    before taking the norm (#190): at ~1e200 scale the squares overflow to
    inf and at ~1e-200 they underflow to 0.0, so a sum-of-squares norm
    wrongly reported 180.0 for a well-defined direction; after max-abs
    scaling every component is in [-1, 1] and math.hypot cannot overflow.
    Degenerate input -- wrong length, zero norm, or a nan/inf component --
    has no direction at all and returns the maximum 180.0, which fails
    closed through the caller's 10-degree gate.
    """
    actual, commanded = tuple(actual), tuple(commanded)
    if len(actual) != 4 or len(commanded) != 4:
        return 180.0

    def normalized(quat):
        if not all(math.isfinite(v) for v in quat):
            return None
        scale = max(abs(v) for v in quat)
        if scale == 0:
            return None
        scaled = tuple(v / scale for v in quat)
        norm = math.hypot(*scaled)
        return tuple(v / norm for v in scaled)

    unit_actual = normalized(actual)
    unit_commanded = normalized(commanded)
    if unit_actual is None or unit_commanded is None:
        return 180.0
    dot = abs(sum(a * b for a, b in zip(unit_actual, unit_commanded)))
    return math.degrees(2.0 * math.acos(min(1.0, dot)))


def _move_accepted(position_error_m, orientation_error_deg,
                   position_tolerance_m, orientation_tolerance_deg) -> bool:
    """Both-gate acceptance for a stepped move (see TableSim.execute)."""
    return (position_error_m <= position_tolerance_m
            and orientation_error_deg <= orientation_tolerance_deg)


def _quaternion_axis_angle(axis, angle_deg) -> tuple[float, float, float, float]:
    """Unit xyzw quaternion for ``angle_deg`` about ``axis`` (right-hand rule)."""
    half = math.radians(angle_deg) / 2
    scale = math.sin(half)
    norm = math.sqrt(sum(c * c for c in axis))
    return (axis[0] / norm * scale, axis[1] / norm * scale,
            axis[2] / norm * scale, math.cos(half))


def _quaternion_multiply(a, b) -> tuple[float, float, float, float]:
    """Hamilton product ``a * b`` of xyzw quaternions: applies ``b`` first, then ``a``."""
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
            aw * bw - ax * bx - ay * by - az * bz)


def _approach_orientation(tilt_deg, heading_deg, roll_deg, base_quaternion):
    """Commanded EE orientation (xyzw) for tilt/heading/roll on a straight-down base.

    Composition (docs/APPROACH_AND_WRIST_ANGLE_CONTROL.md): first the smallest
    rotation leaning the pointing axis (base +Z, straight down) toward the
    heading bearing -- axis ``k = h x Z`` with ``h = (sin H, cos H, 0)``, i.e.
    ``k = (cos H, -sin H, 0)`` -- then a roll about the local (pointing) Z axis:
    ``q = q_tilt(k, tilt) * base * q_z(roll)``. At tilt 0 the tilt factor is the
    identity for every heading, so heading is a no-op there by construction and
    roll leaves the pointing column unchanged. ``base_quaternion`` is the
    backend's own straight-down orientation (Euler(pi, 0, 0) here; the calibrated
    orientation in the Coppelia backend).
    """
    heading = math.radians(heading_deg)
    tilt_axis = (math.cos(heading), -math.sin(heading), 0.0)
    return _quaternion_multiply(
        _quaternion_multiply(_quaternion_axis_angle(tilt_axis, tilt_deg), base_quaternion),
        _quaternion_axis_angle((0.0, 0.0, 1.0), roll_deg))


# Tip point in the EE (link-11 panda_grasptarget) frame: the midpoint
# between the two fingertip ends, 1.13 cm past the grasptarget origin along
# the pointing (+Z local) axis. Measured straight-down in TableSim from the
# finger-link AABBs (EE-local z span [-0.0505, +0.0113]; EE world z minus
# finger AABB bottom = 0.0113 m), hence tips sit z_cm - 3.13 (prompt: 3.1).
# The Coppelia backend's pads are built with the same far end at 0.011 m
# (PAD_TIP_PAST_EE_M) and pass their own offset to the helper below.
_TIP_OFFSET_LOCAL_M = (0.0, 0.0, 0.0113)


def _quaternion_rotate_vector(quaternion, vector):
    """``R(quaternion) @ vector`` for a unit xyzw quaternion (Hamilton form)."""
    x, y, z = vector
    rotated = _quaternion_multiply(
        _quaternion_multiply(quaternion, (x, y, z, 0.0)),
        (-quaternion[0], -quaternion[1], -quaternion[2], quaternion[3]))
    return rotated[:3]


def _angled_ee_target(workspace_target, base_quaternion, commanded_quaternion,
                      tip_offset_local=_TIP_OFFSET_LOCAL_M):
    """EE-link IK target for an angled move: rotate about the TIP, not the EE.

    ``workspace_target`` is the legacy straight-down EE target for the
    commanded (x_cm, y_cm, z_cm). The commanded point for an angled move is
    the TIP point (midpoint between the fingertip ends) at the location it
    would occupy straight-down at the same command, i.e.
    ``tip_target = workspace_target + R_base @ tip_offset``; the EE origin
    IK target is then ``tip_target - R_commanded @ tip_offset``. The hand
    therefore swings (mostly the wrist/hand origin, 10.5 cm behind the EE)
    around a tip point that does not move when only angles change.

    Degenerate cases reduce exactly: tilt = roll = 0 gives
    ``workspace_target`` (callers keep the legacy branch for byte identity
    anyway), and a roll-only move also gives ``workspace_target`` because
    the tip offset lies on the pointing axis, which a roll about that axis
    leaves invariant -- roll already pivots about the tip/axis line through
    the EE origin. The tip guard still sees the real candidate pose, so a
    tilted low finger (off-axis) is certified separately.
    """
    base_offset = _quaternion_rotate_vector(base_quaternion, tip_offset_local)
    commanded_offset = _quaternion_rotate_vector(commanded_quaternion, tip_offset_local)
    return tuple(workspace_target[i] + base_offset[i] - commanded_offset[i]
                 for i in range(3))


def _action_angles(action) -> tuple[float, float, float] | None:
    """``(tilt_deg, heading_deg, roll_deg)`` for a move action, or None if invalid.

    Heading is normalised mod 360. ``None`` (rather than raising) lets callers
    return their usual rejected-action result. Fields are read with getattr so
    duck-typed actions predating the fields keep the all-zero default.
    """
    def _field(name):
        value = getattr(action, name, 0.0)
        return 0.0 if value is None else float(value)
    try:
        tilt_deg, heading_deg, roll_deg = _field("tilt_deg"), _field("heading_deg"), _field("roll_deg")
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (tilt_deg, heading_deg, roll_deg)):
        return None
    if not (0.0 <= tilt_deg <= 60.0 and -90.0 <= roll_deg <= 90.0):
        return None
    return tilt_deg, heading_deg % 360.0, roll_deg


def _aabbs_overlap(a_min, a_max, b_min, b_max) -> bool:
    """Strict world-AABB overlap on every axis (touching faces do not count)."""
    return all(a_min[i] < b_max[i] and b_min[i] < a_max[i] for i in range(3))


def _rehearsal_base_verdict(action) -> dict:
    """JSON-plain shadow rehearsal verdict skeleton (deep-research delta #2).

    ``feasible`` is the predicted execute outcome from between-turns
    evidence only: workspace bounds + single-round IK position/orientation
    gates + the fingertip guard, all mirrored from :meth:`TableSim.execute`.
    It never gates execution (shadow mode). ``predicted_object_collisions``
    is informational and deliberately not part of ``feasible``: a grasp
    descent straddles its target cube, so finger-AABB overlap is the normal
    grasp shape, not a rejection. The held object is excluded from the
    collision prediction because it travels with the gripper, so its
    candidate pose is not its current AABB.
    """
    target = None
    if getattr(action, "kind", None) == "move" and None not in (
            getattr(action, "x_cm", None), getattr(action, "y_cm", None),
            getattr(action, "z_cm", None)):
        target = [float(action.x_cm), float(action.y_cm), float(action.z_cm)]
    return {
        "mode": "shadow",
        "supported": True,
        "feasible": None,
        "would_reject": None,
        "reachable": None,
        "workspace_ok": None,
        "target_workspace_cm": target,
        "predicted_position_error_cm": None,
        "predicted_orientation_error_deg": None,
        "tip_clearance_cm": None,
        "tip_guard_pass": None,
        "predicted_object_collisions": [],
        "candidate_ee_world_m": None,
        "candidate_gripper_aabb_world_m": None,
        "reasons": [],
    }


def _unsupported_rehearsal_verdict(action, reason: str) -> dict:
    """Explicit unsupported verdict (never a silently fabricated prediction)."""
    verdict = _rehearsal_base_verdict(action)
    verdict["supported"] = False
    verdict["reasons"] = [reason]
    return verdict


@dataclass
class SimObject:
    object_id: str
    color: str
    body_id: int
    spawn_x_cm: float   # workspace cm at spawn; NEVER updated as the body moves —
    spawn_y_cm: float   # live pose comes from Bullet state / perception estimates
    height_cm: float    # static body dimension


class TableSim:
    """A real 3D rigid-body simulation with sensor output from the simulated camera."""

    width_cm = WORKSPACE_WIDTH_CM
    height_cm = WORKSPACE_HEIGHT_CM
    table_z = TABLE_Z_M
    move_tolerance_m = 0.02
    move_max_rounds = 4        # IK rounds per commanded move
    move_settle_blocks = 3     # 180-step blocks per round (540 steps max/round)
    move_stall_cm = 0.1        # <0.1 cm improvement over a block/round = stalled
    min_tip_clearance_cm = 0.2
    move_orientation_tolerance_deg = 10.0
    backend = "pybullet"        # SimState.backend label for this simulator backend
    physics_engine = "Bullet"   # SimState.physics_engine label
    time_step_s = 1 / 240       # seconds per physics step; the single source handed to
                                # Bullet in __init__ and used by read_state for sim_time_s
    step_count = 0              # physics steps taken through _step (reset to 0 by __init__)

    def __init__(self, objects=None, *, gui: bool = False):
        try:
            import pybullet as p
            import pybullet_data
        except ImportError as exc:
            raise RuntimeError("Install requirements.txt to run the PyBullet simulation") from exc
        self.p = p
        self.client = p.connect(p.GUI if gui else p.DIRECT)
        p.setAdditionalSearchPath(pybullet_data.getDataPath(), physicsClientId=self.client)
        p.setGravity(0, 0, -9.81, physicsClientId=self.client)
        p.setTimeStep(self.time_step_s, physicsClientId=self.client)
        p.setPhysicsEngineParameter(fixedTimeStep=self.time_step_s, numSolverIterations=100, physicsClientId=self.client)
        p.loadURDF("plane.urdf", physicsClientId=self.client)
        table_collision = p.createCollisionShape(p.GEOM_BOX, halfExtents=(0.30, 0.30, 0.025), physicsClientId=self.client)
        table_visual = p.createVisualShape(p.GEOM_BOX, halfExtents=(0.30, 0.30, 0.025), rgbaColor=(0.72, 0.70, 0.64, 1), physicsClientId=self.client)
        self.table = p.createMultiBody(baseMass=0, baseCollisionShapeIndex=table_collision, baseVisualShapeIndex=table_visual,
            basePosition=(0.45, 0, self.table_z - 0.025), physicsClientId=self.client)
        # Mount at the near table edge so the arm does not pass through the
        # table collision volume while approaching the tabletop.
        self.robot = p.loadURDF("franka_panda/panda.urdf", basePosition=(0, -0.4, self.table_z), useFixedBase=True, flags=p.URDF_USE_INERTIA_FROM_FILE, physicsClientId=self.client)
        self.ee_link = 11
        self.arm_joints = [0, 1, 2, 3, 4, 5, 6]
        self.gripper_joints = [9, 10]
        self.objects: list[SimObject] = []
        scene_objects = objects if objects is not None else [
            ("blue-cube", "blue", 35, 16, 5), ("red-cube", "red", 42, 42, 8)]
        self.body_colors: dict[int, str] = {}
        for name, color, x_cm, y_cm, height_cm in scene_objects:
            bid = self._make_box(color, x_cm, y_cm, height_cm)
            self.objects.append(SimObject(name, color, bid, float(x_cm), float(y_cm), float(height_cm)))
            self.body_colors[bid] = color
        self.held: SimObject | None = None
        self._grasp_constraint: int | None = None
        self._reset_arm()
        self.camera = BulletCamera(self.client, eye=(0.45, 0, 1.45), target=(0.45, 0, self.table_z), width=320, height=240, table_z_m=self.table_z, workspace_origin_m=WORKSPACE_ORIGIN_M)
        self.wrist_camera = BulletCamera(
            self.client,
            eye=(0.0, 0.0, 0.0),
            target=(0.0, 0.0, -0.1),
            width=320,
            height=240,
            fov_deg=75,
            near_m=0.015,
            far_m=0.8,
            table_z_m=self.table_z,
            workspace_origin_m=WORKSPACE_ORIGIN_M,
        )
        # Physics-step clock. Reset steps bypass _step (they call p.stepSimulation
        # directly), so a fresh sim reports 0; the explicit reset keeps it so even
        # if _reset_arm is ever routed through _step. The class-level default
        # makes _step safe to call before this point.
        self.step_count = 0

    @classmethod
    def from_scenario(cls, scenario, *, gui: bool = False):
        """Build a simulator from a :class:`roboarm.scenarios.Scenario`."""
        return cls(scenario.objects, gui=gui)

    def _make_box(self, color, x_cm, y_cm, height_cm):
        p = self.p
        rgba, _ = COLORS[color]
        side = CUBE_SIDE_M
        visual = p.createVisualShape(p.GEOM_BOX, halfExtents=(side / 2, side / 2, height_cm / 200), rgbaColor=rgba, physicsClientId=self.client)
        collision = p.createCollisionShape(p.GEOM_BOX, halfExtents=(side / 2, side / 2, height_cm / 200), physicsClientId=self.client)
        pos = (WORKSPACE_ORIGIN_M[0] + x_cm / 100, WORKSPACE_ORIGIN_M[1] + y_cm / 100, self.table_z + height_cm / 200)
        return p.createMultiBody(baseMass=0.08, baseCollisionShapeIndex=collision, baseVisualShapeIndex=visual, basePosition=pos, physicsClientId=self.client)

    def _reset_arm(self):
        p = self.p
        initial = [0, -0.5, 0, -2.3, 0, 1.8, 0.8]
        for j, q in zip(self.arm_joints, initial):
            p.resetJointState(self.robot, j, q, physicsClientId=self.client)
            p.setJointMotorControl2(self.robot, j, p.POSITION_CONTROL, targetPosition=q, force=120, physicsClientId=self.client)
        for j in self.gripper_joints:
            p.resetJointState(self.robot, j, 0.04, physicsClientId=self.client)
        for _ in range(60):
            p.stepSimulation(physicsClientId=self.client)

    def capture(self) -> CameraFrame:
        """Render the fixed and gripper-mounted RGB-D views at one sim state."""
        primary = self.camera.capture()
        link_state = self.p.getLinkState(
            self.robot,
            self.ee_link,
            computeForwardKinematics=True,
            physicsClientId=self.client,
        )
        link_pos, link_orn = link_state[4], link_state[5]

        def world_point(local_point):
            point, _ = self.p.multiplyTransforms(
                link_pos, link_orn, local_point, (0, 0, 0, 1),
            )
            return point

        # Lens beside the hand at the hand-origin plane, optical axis parallel
        # to the approach axis, image up along local +X so the fingers enter
        # from the bottom and the tabletop fills the rest of the frame. This
        # transplants robosuite's published Panda eye-in-hand mount (camera
        # 0.05 m along hand +X from the hand origin, fovy 75): in this frame
        # the hand origin sits at local z = -0.105 (grasptarget_hand at
        # z = +0.105 from panda_hand), so the eye is (0.05, 0, -0.105) and
        # the target keeps the same x to stay parallel to +Z. The view
        # follows both translation and pose.
        eye = world_point((0.05, 0.0, -0.105))
        target = world_point((0.05, 0.0, 0.095))
        up = world_point((1.0, 0.0, 0.0))
        up = tuple(up[index] - link_pos[index] for index in range(3))
        self.wrist_camera.set_pose(eye, target, up)
        auxiliary = self.wrist_camera.capture()
        return replace(primary, auxiliary_frames=(auxiliary,))

    def _predicted_min_tip_z_above_table_cm(self, joints) -> float:
        """Lowest fingertip height (cm above table) at the IK candidate pose.

        Temporarily places the arm joints at the candidate solution and reads the
        finger-link AABBs (same links/metric as harness GT, PR #73) without
        stepping; restores the exact prior joint positions AND velocities.
        Certifies the commanded destination pose only, not the transit path
        taken while stepping to it (explicit non-claim, #132).
        """
        p = self.p
        saved = [p.getJointState(self.robot, j, physicsClientId=self.client)[:2]
                 for j in self.arm_joints]
        try:
            for j, q in zip(self.arm_joints, joints[:7]):
                p.resetJointState(self.robot, j, float(q), physicsClientId=self.client)
            return min((p.getAABB(self.robot, link, physicsClientId=self.client)[0][2]
                        - self.table_z) * 100 for link in self.gripper_joints)
        finally:
            # Per-joint guarded (#132): one failed restore must not strand the
            # remaining joints at the IK candidate. Every joint is attempted;
            # the first failure is re-raised afterwards so the caller still
            # fails closed (see the guard except in execute).
            restore_error = None
            for j, (q, v) in zip(self.arm_joints, saved):
                try:
                    p.resetJointState(self.robot, j, q, targetVelocity=v,
                                      physicsClientId=self.client)
                except Exception as exc:
                    if restore_error is None:
                        restore_error = exc
            if restore_error is not None:
                raise restore_error

    def _candidate_snapshot(self, joints):
        """EE pose, finger AABBs and min tip height at the IK candidate pose.

        Temporarily places the arm joints at the candidate solution (the
        same save/restore discipline as the fingertip guard: exact joint
        positions AND velocities restored per joint, first failure
        re-raised), reads forward kinematics and the finger-link AABBs
        without stepping, then restores. No physics steps are taken, so a
        held grasp constraint and every body pose are untouched.
        """
        p = self.p
        saved = [p.getJointState(self.robot, j, physicsClientId=self.client)[:2]
                 for j in self.arm_joints]
        try:
            for j, q in zip(self.arm_joints, joints[:7]):
                p.resetJointState(self.robot, j, float(q), physicsClientId=self.client)
            link_state = p.getLinkState(self.robot, self.ee_link, computeForwardKinematics=True,
                                        physicsClientId=self.client)
            aabbs = [p.getAABB(self.robot, link, physicsClientId=self.client)
                     for link in self.gripper_joints]
            min_tip_cm = min((aabb[0][2] - self.table_z) * 100 for aabb in aabbs)
            return link_state[4], link_state[5], aabbs, min_tip_cm
        finally:
            restore_error = None
            for j, (q, v) in zip(self.arm_joints, saved):
                try:
                    p.resetJointState(self.robot, j, q, targetVelocity=v,
                                      physicsClientId=self.client)
                except Exception as exc:
                    if restore_error is None:
                        restore_error = exc
            if restore_error is not None:
                raise restore_error

    def preview_move(self, action: Action) -> dict:
        """Shadow pre-execution rehearsal verdict for a ``move`` action.

        Ghost-pose rehearsal (deep-research 2027-01-02 delta #2; WAA
        pre-execution rehearsal + Mitsubishi US20260373918A1 feasibility
        reporting): runs the FIRST IK round ``execute`` would run, predicts
        the EE pose / orientation error / fingertip clearance / gripper-
        object AABB overlaps at that candidate pose, and returns a
        JSON-plain verdict. Side-effect-free: no physics steps, arm joint
        positions and velocities restored exactly, grasp constraint and
        body poses untouched. Certifies the commanded destination pose
        only, not the transit path (same non-claim as the tip guard).
        Shadow mode: the verdict never gates execution; ``execute``
        decides acceptance exactly as before. Never raises for a malformed
        or unreachable move -- the failure is reported in the verdict.
        """
        p = self.p
        verdict = _rehearsal_base_verdict(action)
        if action.kind != "move":
            verdict["reasons"] = ["preview_move applies to move actions only"]
            return verdict
        if None in (action.x_cm, action.y_cm, action.z_cm):
            verdict["workspace_ok"] = False
            verdict["feasible"], verdict["would_reject"] = False, True
            verdict["reachable"] = False
            verdict["reasons"] = ["move requires x, y, z in workspace cm"]
            return verdict
        x, y, z = action.x_cm, action.y_cm, action.z_cm
        verdict["workspace_ok"] = bool(
            0 <= x <= self.width_cm and 0 <= y <= self.height_cm and 0 <= z <= WORKSPACE_MAX_Z_CM)
        if not verdict["workspace_ok"]:
            verdict["feasible"], verdict["would_reject"] = False, True
            verdict["reachable"] = False
            verdict["reasons"] = [
                f"target is outside the {WORKSPACE_WIDTH_CM:g} x {WORKSPACE_HEIGHT_CM:g} "
                f"x {WORKSPACE_MAX_Z_CM:g} cm workspace"]
            return verdict
        target = (WORKSPACE_ORIGIN_M[0] + x / 100, WORKSPACE_ORIGIN_M[1] + y / 100, self.table_z + z / 100 - 0.02)
        angles = _action_angles(action)
        if angles is None:
            verdict["feasible"], verdict["would_reject"] = False, True
            verdict["reachable"] = False
            verdict["reasons"] = ["move rejected: tilt_deg must be within 0..60, heading_deg finite "
                                  "(normalised mod 360), roll_deg within -90..90"]
            return verdict
        tilt_deg, heading_deg, roll_deg = angles
        base_orientation = p.getQuaternionFromEuler((math.pi, 0, 0))
        angled = tilt_deg != 0.0 or roll_deg != 0.0
        orientation = (_approach_orientation(tilt_deg, heading_deg, roll_deg, base_orientation)
                       if angled else base_orientation)
        # Mirror execute: angled moves pivot about the tip point, so the EE
        # IK target (not the workspace target) is what IK must reach.
        target = (_angled_ee_target(target, base_orientation, orientation)
                  if angled else target)
        try:
            joints = p.calculateInverseKinematics(self.robot, self.ee_link, target, orientation,
                                                  maxNumIterations=100, residualThreshold=1e-4,
                                                  physicsClientId=self.client)
        except Exception as exc:
            verdict["feasible"], verdict["would_reject"] = False, True
            verdict["reachable"] = False
            verdict["reasons"] = [f"inverse kinematics failed ({type(exc).__name__}: {exc})"]
            return verdict
        if len(joints) < len(self.arm_joints):
            verdict["feasible"], verdict["would_reject"] = False, True
            verdict["reachable"] = False
            verdict["reasons"] = [f"inverse kinematics returned {len(joints)} joints "
                                  f"(expected at least {len(self.arm_joints)})"]
            return verdict
        try:
            ee_pos, ee_orn, finger_aabbs, min_tip_cm = self._candidate_snapshot(joints)
        except Exception as exc:
            verdict["feasible"], verdict["would_reject"] = False, True
            verdict["reachable"] = False
            verdict["reasons"] = [f"candidate pose check failed ({type(exc).__name__}: {exc})"]
            return verdict
        position_error_m = math.dist(ee_pos, target)
        orientation_error = _orientation_error_deg(ee_orn, orientation)
        verdict["predicted_position_error_cm"] = round(position_error_m * 100, 3)
        verdict["predicted_orientation_error_deg"] = round(orientation_error, 3)
        verdict["reachable"] = _move_accepted(position_error_m, orientation_error,
                                              self.move_tolerance_m,
                                              self.move_orientation_tolerance_deg)
        verdict["tip_clearance_cm"] = round(min_tip_cm, 3)
        verdict["tip_guard_pass"] = bool(min_tip_cm >= self.min_tip_clearance_cm)
        gripper_min = [min(aabb[0][i] for aabb in finger_aabbs) for i in range(3)]
        gripper_max = [max(aabb[1][i] for aabb in finger_aabbs) for i in range(3)]
        verdict["candidate_ee_world_m"] = [round(float(v), 6) for v in ee_pos]
        verdict["candidate_gripper_aabb_world_m"] = [
            [round(float(v), 6) for v in gripper_min],
            [round(float(v), 6) for v in gripper_max]]
        collisions = []
        for obj in self.objects:
            if obj is self.held:
                continue  # travels with the gripper; current AABB is not its candidate pose
            obj_min, obj_max = p.getAABB(obj.body_id, physicsClientId=self.client)
            if _aabbs_overlap(gripper_min, gripper_max, obj_min, obj_max):
                collisions.append(obj.object_id)
        verdict["predicted_object_collisions"] = collisions
        reasons = []
        if position_error_m > self.move_tolerance_m:
            reasons.append(f"predicted position error {position_error_m * 100:.2f} cm exceeds "
                           f"{self.move_tolerance_m * 100:.1f} cm")
        elif orientation_error > self.move_orientation_tolerance_deg:
            reasons.append(f"predicted orientation error {orientation_error:.1f} deg exceeds "
                           f"{self.move_orientation_tolerance_deg:.1f} deg")
        if not verdict["tip_guard_pass"]:
            reasons.append(f"predicted fingertip height {min_tip_cm:.2f} cm above the table "
                           f"(minimum {self.min_tip_clearance_cm:.2f} cm)")
        verdict["reasons"] = reasons
        verdict["feasible"] = bool(verdict["reachable"] and verdict["tip_guard_pass"])
        verdict["would_reject"] = not verdict["feasible"]
        return verdict

    def execute(self, action: Action) -> ActionResult:
        p = self.p
        if action.kind == "move":
            if None in (action.x_cm, action.y_cm, action.z_cm):
                return ActionResult(False, "move requires x, y, z in workspace cm")
            x, y, z = action.x_cm, action.y_cm, action.z_cm
            if not (0 <= x <= self.width_cm and 0 <= y <= self.height_cm and 0 <= z <= WORKSPACE_MAX_Z_CM):
                return ActionResult(False, f"target is outside the {WORKSPACE_WIDTH_CM:g} x {WORKSPACE_HEIGHT_CM:g} x {WORKSPACE_MAX_Z_CM:g} cm workspace")
            # Workspace origin is the front-left table corner; the robot receives metres.
            # The API's z is object-bottom clearance; Panda grasp target sits
            # near a short cube's vertical center (2 cm below the top). EE sits
            # z-2, tips about z-3.1; the per-round guard below rejects predicted
            # tips <0.2 cm above the table (effective minimum z about 3.3).
            angles = _action_angles(action)
            if angles is None:
                return ActionResult(False, "move rejected: tilt_deg must be within 0..60, heading_deg finite "
                                           "(normalised mod 360), roll_deg within -90..90")
            tilt_deg, heading_deg, roll_deg = angles
            # Commanded (x, y, z) keeps its legacy meaning below, but an angled
            # move pivots the hand about the TIP point (midpoint between the
            # fingertip ends, _TIP_OFFSET_LOCAL_M past the EE origin), not
            # about the EE/wrist: the EE IK target is offset back along the
            # commanded pointing axis so the tip lands exactly where it would
            # straight-down at the same command (see _angled_ee_target).
            # grasp_z_cm therefore still places the fingertip midpoint
            # 3.1 cm below z_cm when angled; only the off-axis low finger
            # drops further, which the per-round tip guard below certifies on
            # the actual candidate pose.
            target = (WORKSPACE_ORIGIN_M[0] + x / 100, WORKSPACE_ORIGIN_M[1] + y / 100, self.table_z + z / 100 - 0.02)
            # Keep today's exact orientation path when no angle is in effect
            # (tilt and roll both 0; heading alone is a no-op at tilt 0), so the
            # default behaviour -- IK seeding included -- is byte-identical.
            # Otherwise compose tilt-then-roll on the same straight-down base
            # and pivot about the tip. IK stays seeded from the current joints
            # (PyBullet default); sequential seeding was materially more
            # reliable in probes.
            angled = tilt_deg != 0.0 or roll_deg != 0.0
            base_orientation = p.getQuaternionFromEuler((math.pi, 0, 0))
            orientation = (_approach_orientation(tilt_deg, heading_deg, roll_deg, base_orientation)
                           if angled else base_orientation)
            target = (_angled_ee_target(target, base_orientation, orientation)
                      if angled else target)
            prev_round_err_m = None
            error = math.inf
            orientation_error = math.inf
            for _round in range(self.move_max_rounds):
                joints = p.calculateInverseKinematics(self.robot, self.ee_link, target, orientation, maxNumIterations=100, residualThreshold=1e-4, physicsClientId=self.client)
                if len(joints) >= len(self.arm_joints):
                    try:
                        min_tip_cm = self._predicted_min_tip_z_above_table_cm(joints)
                    except Exception as exc:  # fail closed: guard is a safety invariant
                        return ActionResult(False, f"move rejected: fingertip clearance check failed ({type(exc).__name__}: {exc})")
                    if min_tip_cm < self.min_tip_clearance_cm:
                        return ActionResult(False,
                            f"move rejected before execution: predicted fingertip height {min_tip_cm:.2f} cm "
                            f"above the table (minimum {self.min_tip_clearance_cm:.2f} cm); increase z_cm")
                for j, q in zip(self.arm_joints, joints[:7]):
                    p.setJointMotorControl2(self.robot, j, p.POSITION_CONTROL, targetPosition=q, force=120, maxVelocity=1.5, physicsClientId=self.client)
                prev_block_err_m = None
                for _block in range(self.move_settle_blocks):
                    self._step(180)  # first block == the pre-rounds behaviour
                    link_state = p.getLinkState(self.robot, self.ee_link, computeForwardKinematics=True,
                                                physicsClientId=self.client)
                    error = math.dist(link_state[4], target)
                    orientation_error = _orientation_error_deg(link_state[5], orientation)
                    # Both gates must pass; orientation is judged only when
                    # position passes (position-first detail precedence below).
                    if _move_accepted(error, orientation_error, self.move_tolerance_m,
                                      self.move_orientation_tolerance_deg):
                        return ActionResult(True, f"Panda arm reached target (position error {error * 100:.1f} cm, "
                                                  f"orientation error {orientation_error:.1f} deg)")
                    if error <= self.move_tolerance_m:
                        break  # position passes, orientation fails -> next re-IK round
                    if prev_block_err_m is not None and (prev_block_err_m - error) * 100 < self.move_stall_cm:
                        break  # settling stalled -> fresh IK round
                    prev_block_err_m = error
                if error <= self.move_tolerance_m:
                    continue  # orientation-only failure: all rounds before terminal reject
                if prev_round_err_m is not None and (prev_round_err_m - error) * 100 < self.move_stall_cm:
                    break  # re-IK stopped helping -> reject below
                prev_round_err_m = error
            if error > self.move_tolerance_m:
                detail = f"move failed: end-effector position error {error * 100:.1f} cm exceeds 2.0 cm"
                if angled:
                    detail += (f"; requested tilt_deg={tilt_deg:g}, heading_deg={heading_deg:g}, "
                               f"roll_deg={roll_deg:g}; retry smaller angles at higher z_cm")
                return ActionResult(False, detail)
            detail = (f"move failed: end-effector orientation error {orientation_error:.1f} deg "
                      f"exceeds {self.move_orientation_tolerance_deg:.1f} deg "
                      f"(position error {error * 100:.1f} cm)")
            if angled:
                detail += (f"; requested tilt_deg={tilt_deg:g}, heading_deg={heading_deg:g}, "
                           f"roll_deg={roll_deg:g}; retry smaller angles at higher z_cm")
            return ActionResult(False, detail)
        if action.kind == "gripper" and action.state in ("open", "closed"):
            if action.state == "closed" and (self.held is not None or self._grasp_constraint is not None):
                held_id = self.held.object_id if self.held is not None else "an object"
                return ActionResult(False, f"grasp failed: gripper already holding {held_id}; open the gripper before closing again")
            width = 0.04 if action.state == "open" else 0.0
            for j in self.gripper_joints:
                p.setJointMotorControl2(self.robot, j, p.POSITION_CONTROL, targetPosition=width, force=40, physicsClientId=self.client)
            self._step(120)
            if action.state == "closed":
                contacts = p.getContactPoints(bodyA=self.robot, physicsClientId=self.client)
                # PyBullet link index equals joint index for this URDF:
                # panda_finger_joint1/2 -> links 9/10, hand = 8 (c[3] is linkIndexA).
                finger_links = set(self.gripper_joints)
                finger_links_by_body: dict[int, set[int]] = {}
                for c in contacts:
                    if c[2] in self.body_colors and c[3] in finger_links:
                        finger_links_by_body.setdefault(c[2], set()).add(c[3])
                candidates = [o for o in self.objects if finger_links <= finger_links_by_body.get(o.body_id, set())]
                if len(candidates) == 0:
                    return ActionResult(False, "grasp failed: gripper closed without both fingers contacting a single scene object")
                if len(candidates) > 1:
                    return ActionResult(False, "grasp failed: gripper closed with both fingers contacting multiple scene objects (ambiguous grasp)")
                self.held = candidates[0]
                # Defensive remove-before-create: unreachable after the
                # already-holding guard above, kept so at most one grasp
                # constraint can ever exist.
                if self._grasp_constraint is not None:
                    p.removeConstraint(self._grasp_constraint, physicsClientId=self.client)
                    self._grasp_constraint = None
                # Contact is required first; then a fixed grasp constraint
                # stabilizes the rigid-body grasp against solver jitter.
                link = self.ee_link
                link_pose = p.getLinkState(self.robot, link, computeForwardKinematics=True, physicsClientId=self.client)
                body_pose = p.getBasePositionAndOrientation(self.held.body_id, physicsClientId=self.client)
                inv_pos, inv_orn = p.invertTransform(link_pose[4], link_pose[5])
                rel_pos, rel_orn = p.multiplyTransforms(inv_pos, inv_orn, body_pose[0], body_pose[1])
                self._grasp_constraint = p.createConstraint(self.robot, link, self.held.body_id, -1, p.JOINT_FIXED,
                    (0, 0, 0), rel_pos, (0, 0, 0), parentFrameOrientation=rel_orn, physicsClientId=self.client)
                p.changeConstraint(self._grasp_constraint, maxForce=100, physicsClientId=self.client)
            else:
                self._release_grasp()
            return ActionResult(True, "parallel jaw gripper " + action.state)
        return ActionResult(False, "unknown or malformed action")

    def _release_grasp(self) -> None:
        """Remove the single tracked grasp constraint (if any) and clear held."""
        if self._grasp_constraint is not None:
            self.p.removeConstraint(self._grasp_constraint, physicsClientId=self.client)
            self._grasp_constraint = None
        self.held = None

    def _step(self, count):
        for _ in range(count):
            self.p.stepSimulation(physicsClientId=self.client)
        self.step_count += count

    def read_state(self) -> SimState:
        """Backend-neutral snapshot of the simulator state (see roboarm.state).

        Simulator ground truth for diagnostics and GUI display only; it is never
        model-visible (label it ``not_model_visible`` when logged). Every value
        is JSON-plain: floats, ints, strs, bools, ``None`` and tuples of them.
        PyBullet keeps no simulated clock, so ``sim_time_s`` is derived as
        ``step_count * time_step_s``. Poses and velocities are world-frame.
        """
        p = self.p
        link_state = p.getLinkState(self.robot, self.ee_link, computeForwardKinematics=True,
                                    physicsClientId=self.client)
        held_id = self.held.body_id if self.held is not None else None
        objects = []
        for obj in self.objects:
            position, quaternion = self.get_body_pose(obj.body_id)
            linear, angular = self.get_body_velocity(obj.body_id)
            objects.append(ObjectState(
                int(obj.body_id), obj.object_id, obj.color, position, quaternion, linear, angular,
                obj.body_id == held_id,
            ))
        return SimState(
            backend=self.backend,
            physics_engine=self.physics_engine,
            sim_time_s=self.step_count * self.time_step_s,
            step_count=self.step_count,
            joint_positions_rad=tuple(
                float(p.getJointState(self.robot, j, physicsClientId=self.client)[0])
                for j in self.arm_joints),
            finger_positions=tuple(
                float(p.getJointState(self.robot, j, physicsClientId=self.client)[0])
                for j in self.gripper_joints),
            ee_position_m=tuple(float(v) for v in link_state[4]),
            ee_quaternion_xyzw=tuple(float(v) for v in link_state[5]),
            objects=tuple(objects),
            held_id=held_id,
        )

    def get_body_pose(self, body_id: int) -> tuple[tuple[float, float, float], tuple[float, float, float, float]]:
        """World-frame ``(position_m, quaternion_xyzw)`` of a rigid body as plain floats.

        Raises ``ValueError`` naming the id when the backend knows no such body,
        so callers need not handle a backend-specific exception type.
        """
        try:
            position, quaternion = self.p.getBasePositionAndOrientation(body_id, physicsClientId=self.client)
        except self.p.error as exc:
            if not self.p.isConnected(self.client):
                raise  # a different failure (simulator closed): keep the backend's own error
            raise ValueError(f"unknown body_id {body_id!r}") from exc
        return tuple(float(v) for v in position), tuple(float(v) for v in quaternion)

    def get_body_velocity(self, body_id: int) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        """World-frame ``(linear_m_s, angular_rad_s)`` of a rigid body as plain floats.

        Raises ``ValueError`` naming the id when the backend knows no such body
        (same contract as :meth:`get_body_pose`).
        """
        try:
            linear, angular = self.p.getBaseVelocity(body_id, physicsClientId=self.client)
        except self.p.error as exc:
            if not self.p.isConnected(self.client):
                raise  # a different failure (simulator closed): keep the backend's own error
            raise ValueError(f"unknown body_id {body_id!r}") from exc
        return tuple(float(v) for v in linear), tuple(float(v) for v in angular)

    @property
    def grasp_constraint_active(self) -> bool:
        """True while the gripper holds an object through the grasp constraint."""
        return self._grasp_constraint is not None

    def close(self):
        if self.p.isConnected(self.client):
            self.p.disconnect(physicsClientId=self.client)
