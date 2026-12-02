"""Propeller lifting surface: a vortex lattice on the blade's helicoidal mean surface.

The blade between hub and tip is divided into M spanwise strips (uniform, the tip vortex set in by a quarter strip) and N
chordwise panels. Each panel carries a horseshoe vortex of strength Γ: a bound segment on its quarter-chord line, two legs along
the strip edges from there to the trailing edge, and two helical trailing vortices from the trailing edge downstream.
The Z blades are identical; the hub carries image trailers of opposite strength at r_h²/r (as in the lifting line).
At the control point of every panel (three-quarter chord, mid-strip) the flow is tangent to the mean camber surface,
linearised on the nose–tail helicoid of the section (thin-wing boundary condition, J. E. Kerwin and C.-S. Lee, Prediction
of steady and unsteady marine propeller performance by numerical lifting-surface theory, Trans. SNAME 86, 1978):

    (U + u) · (n − y_c'(s) e_c) = 0,

with U the inflow relative to the blade (advance speed and ωr), u the induced velocity of every horseshoe of every
blade, n the normal to the helicoid and y_c' the slope of the meanline along the chord. The meanline is the NACA a = 0.8
line of each section's camber (Abbott and von Doenhoff, Theory of Wing Sections, 1959, eq. 4.26); a section given only
as a polar takes the a = 0.8 camber that reproduces its zero-lift angle.

The trailing vortices are helices with the hydrodynamic pitch of the flow: it comes from the induced velocities of the
spanwise circulation (lifting-line induction factors), and the solution is repeated until the circulation settles.
Forces: Kutta–Joukowski on the bound segments with the local velocity (which includes the leading-edge suction), plus
the section drag along the local flow. Thickness, skew and rake are not modelled, and the wake does not contract.
"""
import math

import numpy as np

from . import lifting_line as ll

A08 = 0.8
A08_IDEAL_ANGLE = math.radians(1.54)  # ideal angle of attack of the a = 0.8 meanline per unit ideal lift coefficient
A08_MAX_CAMBER = 0.0679               # maximum camber ratio per unit ideal lift coefficient


def meanline(x, a=A08):
    """NACA a-series meanline ordinate y_c/c for an ideal lift coefficient of 1 (Abbott and von Doenhoff 1959)."""
    x = np.asarray(x, float)
    g = -1 / (1 - a) * (a**2 * (0.5 * math.log(a) - 0.25) + 0.25)
    h = 1 / (1 - a) * (0.5 * (1 - a) ** 2 * math.log(1 - a) - 0.25 * (1 - a) ** 2) + g
    with np.errstate(divide='ignore', invalid='ignore'):
        t1 = np.where(np.abs(a - x) > 0, 0.5 * (a - x) ** 2 * np.log(np.abs(a - x)), 0.0)
        t2 = np.where(1 - x > 0, 0.5 * (1 - x) ** 2 * np.log(1 - x), 0.0)
        t3 = np.where(x > 0, x * np.log(x), 0.0)
    return 1 / (2 * math.pi * (a + 1)) * (1 / (1 - a) * (t1 - t2 + 0.25 * (1 - x) ** 2 - 0.25 * (a - x) ** 2) - t3 + g - h * x)


def meanline_slope(x, a=A08, step=1e-6):
    x = np.clip(np.asarray(x, float), step, 1 - step)
    return (meanline(x + step, a) - meanline(x - step, a)) / (2 * step)


def camber_from_zero_lift(alpha0_deg):
    """Camber ratio f/c of the a = 0.8 meanline whose thin-aerofoil zero-lift angle is alpha0 (α₀ = α_i − C_Li/2π)."""
    ideal = -math.radians(alpha0_deg) / (1 / (2 * math.pi) - A08_IDEAL_ANGLE)
    return A08_MAX_CAMBER * ideal


def _segments_velocity(points, starts, ends, core):
    """Velocity at `points` (P × 3) induced by unit-strength straight segments (S × 3 each), summed: Biot–Savart with a
    small core that removes the singularity on and along a segment."""
    r1 = points[:, None, :] - starts[None, :, :]
    r2 = points[:, None, :] - ends[None, :, :]
    cross = np.cross(r1, r2)
    cross2 = np.einsum('psk,psk->ps', cross, cross)
    n1, n2 = np.linalg.norm(r1, axis=2), np.linalg.norm(r2, axis=2)
    r0 = ends - starts
    length2 = np.einsum('sk,sk->s', r0, r0)
    dot = np.einsum('sk,psk->ps', r0, r1 / np.maximum(n1, 1e-30)[..., None] - r2 / np.maximum(n2, 1e-30)[..., None])
    factor = dot / (4 * math.pi * (cross2 + (core**2) * length2[None, :]))
    return np.einsum('ps,psk->pk', factor, cross)


def _rotate(points, angle):
    c, s = math.cos(angle), math.sin(angle)
    out = points.copy()
    out[..., 1] = c * points[..., 1] - s * points[..., 2]
    out[..., 2] = s * points[..., 1] + c * points[..., 2]
    return out


class Blade:
    """Lattice geometry of the key blade (blade-fixed axes: x downstream along the shaft, the key blade along y). The
    relative flow is V_A along x and ωr along +θ; a section at radius r lies on the helix of geometric pitch angle φ."""

    def __init__(self, tip_radius_m, hub_radius_m, radius_m, chord_m, pitch_angle_deg, camber_ratio, spanwise, chordwise):
        self.R, self.rh = float(tip_radius_m), float(hub_radius_m)
        if not 4 <= spanwise <= 40:
            raise ValueError('The lifting surface needs 4–40 spanwise strips')
        # uniform strips with the tip vortex set in by a quarter strip (Kerwin and Lee 1978): the lattice converges with
        # the number of strips, which cosine spacing to the tip does not guarantee for a lifting surface
        width = (self.R - self.rh) / (spanwise + 0.25)
        self.rv = self.rh + width * np.arange(spanwise + 1)
        self.rc = 0.5 * (self.rv[1:] + self.rv[:-1])
        self.N = int(chordwise)
        if not 2 <= self.N <= 30:
            raise ValueError('The lifting surface needs 2–30 chordwise panels')
        floor = 0.02 * self.R  # a finite tip chord keeps the tip strip well conditioned
        self.chord = lambda r: np.maximum(np.interp(r, radius_m, chord_m), floor)  # noqa: E731
        self.phi = lambda r: np.radians(np.interp(r, radius_m, pitch_angle_deg))  # noqa: E731
        self.camber = lambda r: np.interp(r, radius_m, camber_ratio)  # noqa: E731
        edges = np.linspace(0.0, 1.0, self.N + 1)
        self.xi_bound = edges[:-1] + 0.25 / self.N
        self.xi_control = edges[:-1] + 0.75 / self.N

    def point(self, r, xi):
        """Point of the nose–tail helicoid at radius r and chord fraction xi (0 leading edge, 1 trailing edge); the
        mid-chord lies on the key blade's generator (no skew or rake)."""
        r, xi = np.broadcast_arrays(np.asarray(r, float), np.asarray(xi, float))
        s = (xi - 0.5) * self.chord(r)
        phi = self.phi(r)
        theta = s * np.cos(phi) / r
        return np.stack([s * np.sin(phi), r * np.cos(theta), r * np.sin(theta)], axis=-1)

    def frame(self, r, xi):
        """Chord direction e_c, radial direction e_r and normal n = e_c × e_r (towards the suction side, upstream)."""
        p = self.point(r, xi)
        theta = np.arctan2(p[..., 2], p[..., 1])
        phi = self.phi(r)
        tangential = np.stack([np.zeros_like(theta), -np.sin(theta), np.cos(theta)], axis=-1)
        radial = np.stack([np.zeros_like(theta), np.cos(theta), np.sin(theta)], axis=-1)
        e_c = np.sin(phi)[..., None] * np.array([1.0, 0.0, 0.0]) + np.cos(phi)[..., None] * tangential
        return e_c, radial, np.cross(e_c, radial), tangential


def wake_angles(turns, per_turn, first_deg=0.25, growth=1.2):
    """Angles of the wake nodes: steps of `first_deg` at the trailing edge growing geometrically to 360°/per_turn, so the
    near wake, close to the blade's control points, is finely resolved."""
    largest = 2 * math.pi / per_turn
    steps, step, total = [], math.radians(first_deg), 0.0
    while total < 2 * math.pi * turns:
        steps.append(step)
        total += step
        step = min(step * growth, largest)
    return np.concatenate([[0.0], np.cumsum(steps)])


def _helix(start, pitch, turns, per_turn):
    """Points of a helix about x from `start`, advancing h = pitch/(2π) per radian downstream and turning towards +θ."""
    r = math.hypot(start[1], start[2])
    theta0 = math.atan2(start[2], start[1])
    phi = wake_angles(turns, per_turn)
    return np.stack([start[0] + pitch * phi, r * np.cos(theta0 + phi), r * np.sin(theta0 + phi)], axis=-1)


def analyse(*, blades, tip_radius_m, hub_radius_m, radius_m, chord_m, pitch_angle_deg, camber_ratio, rho, advance_speed_m_s,
            rpm, drag=None, spanwise=12, chordwise=8, wake_turns=6, per_turn=24, alignments=6, hub_image=True):
    """Steady lifting-surface analysis. `camber_ratio` is f/c of the a = 0.8 meanline along the stations; `drag(r, alpha_deg,
    speed_times_chord)` (or None) the section drag coefficient at the strip's effective angle of attack."""
    Z = int(blades)
    omega = 2 * math.pi * float(rpm) / 60
    VA = float(advance_speed_m_s)
    if omega <= 0 or VA < 0:
        raise ValueError('The lifting surface needs a positive shaft speed and a non-negative advance speed')
    blade = Blade(tip_radius_m, hub_radius_m, radius_m, chord_m, pitch_angle_deg, camber_ratio, spanwise, chordwise)
    M, N, R, rv, rc = len(blade.rc), blade.N, blade.R, blade.rv, blade.rc
    core = 1e-4 * R

    # control points and their normals (tilted by the camber slope)
    rr, xx = np.meshgrid(rc, blade.xi_control, indexing='ij')                  # M × N
    control = blade.point(rr, xx).reshape(-1, 3)
    e_c, _, normal, tangential = blade.frame(rr, xx)
    ideal = blade.camber(rr) / A08_MAX_CAMBER
    tilted = (normal - (ideal * meanline_slope(xx))[..., None] * e_c).reshape(-1, 3)
    radius_c = np.hypot(control[:, 1], control[:, 2])
    inflow_c = VA * np.array([1.0, 0.0, 0.0]) + omega * radius_c[:, None] * tangential.reshape(-1, 3)

    # bound segments (strip i, panel j) and their midpoints
    rb, xb = np.meshgrid(rv, blade.xi_bound, indexing='ij')                    # (M + 1) × N
    bound_points = blade.point(rb, xb)
    b_start, b_end = bound_points[:-1], bound_points[1:]                         # M × N × 3
    midpoints = 0.5 * (b_start + b_end).reshape(-1, 3)
    targets = np.vstack([control, midpoints])

    # chordwise legs along each strip edge from every bound line to the trailing edge
    fine = 4
    xi_leg = [np.concatenate([np.linspace(xb0, 1.0, max(2, int((1.0 - xb0) * N * fine) + 1))]) for xb0 in blade.xi_bound]

    def blade_copies(segments):
        """All Z blades of a set of segments (start, end)."""
        starts, ends = segments
        return (np.concatenate([_rotate(starts, 2 * math.pi * k / Z) for k in range(Z)]),
                np.concatenate([_rotate(ends, 2 * math.pi * k / Z) for k in range(Z)]))

    def leg_influence():
        legs = np.zeros((M + 1, N, targets.shape[0], 3))
        for k in range(M + 1):
            for j in range(N):
                pts = blade.point(np.full(xi_leg[j].size, rv[k]), xi_leg[j])
                starts, ends = blade_copies((pts[:-1], pts[1:]))
                legs[k, j] = _segments_velocity(targets, starts, ends, core)
        return legs

    def bound_influence():
        out = np.zeros((M, N, targets.shape[0], 3))
        for i in range(M):
            starts, ends = blade_copies((b_start[i], b_end[i]))
            for j in range(N):
                sel = np.arange(Z) * N + j
                out[i, j] = _segments_velocity(targets, starts[sel], ends[sel], core)
        return out

    def wake_influence(hydro_pitch):
        """Velocity of a unit helical trailer leaving the trailing edge at every strip edge (all blades, with images)."""
        out = np.zeros((M + 1, targets.shape[0], 3))
        for k in range(M + 1):
            te = blade.point(rv[k], 1.0)
            path = _helix(te, hydro_pitch[k], wake_turns, per_turn)
            starts, ends = path[:-1], path[1:]
            if hub_image and blade.rh > 0:  # the image: same pitch and angles at r_h²/r, opposite strength (reversed)
                scale = blade.rh**2 / rv[k] ** 2
                image = path * np.array([1.0, scale, scale])
                starts, ends = np.vstack([starts, image[1:]]), np.vstack([ends, image[:-1]])
            starts, ends = blade_copies((starts, ends))
            out[k] = _segments_velocity(targets, starts, ends, core)
        return out

    legs, bound = leg_influence(), bound_influence()
    # first wake pitch: the undisturbed flow; then the induced flow of the spanwise circulation (lifting-line factors)
    hydro = np.full(M + 1, max(VA / omega, 0.02 * R))
    gamma = np.zeros((M, N))
    history = []
    for _ in range(int(alignments)):
        wake = wake_influence(hydro)
        # influence of the horseshoe (i, j): bound + legs and trailers at edge i + 1 minus those at edge i
        horseshoe = bound + (legs[1:] - legs[:-1]) + (wake[1:] - wake[:-1])[:, None]
        system = np.einsum('ijpk,pk->pij', horseshoe[:, :, :control.shape[0]], tilted).reshape(control.shape[0], M * N)
        rhs = -np.einsum('pk,pk->p', inflow_c, tilted)
        gamma = np.linalg.solve(system, rhs).reshape(M, N)
        spanwise_gamma = gamma.sum(axis=1)
        UA, UT = ll.influence(rc, rv, np.tan(np.arctan2(VA + 0 * rc, omega * rc)), Z, blade.rh if hub_image else None)
        ua, ut = UA @ spanwise_gamma, UT @ spanwise_gamma
        for _ in range(30):  # wake pitch aligned with the induced flow of this circulation
            tan_bi = (VA + ua) / np.maximum(omega * rc + ut, 1e-6 * omega * R)
            UA, UT = ll.influence(rc, rv, tan_bi, Z, blade.rh if hub_image else None)
            ua_new, ut_new = UA @ spanwise_gamma, UT @ spanwise_gamma
            done = np.max(np.abs(ua_new - ua)) + np.max(np.abs(ut_new - ut)) < 1e-9 * omega * R
            ua, ut = 0.5 * (ua + ua_new), 0.5 * (ut + ut_new)
            if done:
                break
        tan_bi = (VA + ua) / np.maximum(omega * rc + ut, 1e-6 * omega * R)
        hydro_c = rc * tan_bi
        hydro = np.interp(rv, rc, hydro_c)
        history.append(spanwise_gamma.copy())
        if len(history) > 1 and np.max(np.abs(history[-1] - history[-2])) < 1e-3 * np.max(np.abs(history[-1])):
            break  # the circulation has settled to 0.1 %: the wake pitch follows it

    # forces: Kutta–Joukowski on the bound segments with the local velocity
    total = np.einsum('ijpk,ij->pk', horseshoe, gamma)
    v_mid = total[control.shape[0]:].reshape(M, N, 3)
    mid = midpoints.reshape(M, N, 3)
    r_mid = np.hypot(mid[..., 1], mid[..., 2])
    th_mid = np.arctan2(mid[..., 2], mid[..., 1])
    tangential_mid = np.stack([np.zeros_like(th_mid), -np.sin(th_mid), np.cos(th_mid)], axis=-1)
    local = VA * np.array([1.0, 0.0, 0.0]) + omega * r_mid[..., None] * tangential_mid + v_mid
    dl = b_end - b_start
    force = rho * gamma[..., None] * np.cross(local, dl)
    thrust_strip = -force[..., 0].sum(axis=1)
    torque_strip = (r_mid * np.einsum('ijk,ijk->ij', force, tangential_mid)).sum(axis=1)

    # section drag of every strip along its mean local flow
    dr = np.diff(rv)
    w_strip = local.mean(axis=1)
    speed = np.linalg.norm(w_strip, axis=1)
    beta = np.arctan2(w_strip[:, 0], np.einsum('ik,ik->i', w_strip, tangential_mid.mean(axis=1)))
    alpha = np.degrees(blade.phi(rc) - beta)
    chord_c = blade.chord(rc)
    cl_strip = 2 * gamma.sum(axis=1) / (speed * chord_c)
    cd = np.zeros(M) if drag is None else np.asarray(drag(rc, alpha, speed * chord_c), float)
    drag_force = 0.5 * rho * speed**2 * chord_c * cd * dr
    thrust_strip = thrust_strip - drag_force * np.sin(beta)
    torque_strip = torque_strip + drag_force * np.cos(beta) * rc
    T, Q = Z * float(thrust_strip.sum()), Z * float(torque_strip.sum())
    converged = len(history) > 1 and np.max(np.abs(history[-1] - history[-2])) < 1e-3 * np.max(np.abs(history[-1]))
    return {'radius_m': rc, 'dr_m': dr, 'thrust_n': T, 'torque_nm': Q, 'omega_rad_s': omega,
            'circulation_m2_s': gamma.sum(axis=1), 'chordwise_circulation_m2_s': gamma, 'beta_i_rad': beta, 'alpha_deg': alpha,
            'relative_velocity_m_s': speed, 'cl': cl_strip, 'cd': cd, 'chord_m': chord_c, 'd_thrust_n_m': Z * thrust_strip / dr,
            'd_torque_nm_m': Z * torque_strip / dr, 'ua_m_s': ua, 'ut_m_s': ut, 'converged': bool(converged),
            'alignments': len(history)}


def rotor_result(rotor, fluid, *, velocity_m_s, rpm, spanwise=12, chordwise=8):
    """Lifting-surface analysis of an AxialRotor in the format of the blade-element result. Each section's camber is the
    a = 0.8 meanline with the zero-lift angle of its polar; its drag comes from the polar at the strip's angle of attack."""
    from .sections import zero_lift_angle
    R = rotor.tip_radius_m
    r = rotor.radius_m
    camber = np.array([camber_from_zero_lift(float(np.atleast_1d(zero_lift_angle(rotor.section, ri))[0])) for ri in r])
    rho, mu = fluid.density_kg_m3, fluid.viscosity_pa_s

    def drag(radius, alpha_deg, speed_chord):
        return np.asarray(rotor.section(np.asarray(alpha_deg, float), rho * np.asarray(speed_chord) / mu, radius)[1], float)
    out = analyse(blades=rotor.blades, tip_radius_m=R, hub_radius_m=rotor.hub_radius_m, radius_m=r, chord_m=rotor.chord_m,
                  pitch_angle_deg=rotor.twist_deg + rotor.pitch_deg, camber_ratio=camber, rho=rho, advance_speed_m_s=velocity_m_s,
                  rpm=rpm, drag=drag, spanwise=spanwise, chordwise=chordwise)
    T, Q, omega = out['thrust_n'], out['torque_nm'], out['omega_rad_s']
    power = Q * omega
    n, D, V = rpm / 60, 2 * R, float(velocity_m_s)
    coefficients = {'KT': T / (rho * n**2 * D**4), 'KQ': Q / (rho * n**2 * D**5), 'CP_prop': power / (rho * n**3 * D**5)}
    if V > 0:
        coefficients.update(J=V / (n * D), CT=T / (0.5 * rho * math.pi * R**2 * V**2))
    coefficients['efficiency'] = T * V / power if V > 0 and power > 0 else None
    warnings = [] if out['converged'] else ['The wake alignment of the lifting surface did not settle; last iterate used']
    if getattr(rotor.section, 'synthetic', False):
        warnings.append(f'Synthetic demonstration section polar ({rotor.section.name}): camber from its zero-lift angle')
    rc = out['radius_m']
    mach = out['relative_velocity_m_s'] / fluid.speed_of_sound_m_s
    stations = [{
        'r_over_R': round(float(rc[i] / R), 5), 'radius_m': float(rc[i]), 'chord_m': float(out['chord_m'][i]),
        'phi_deg': float(np.degrees(out['beta_i_rad'][i])), 'alpha_deg': float(out['alpha_deg'][i]), 'cl': float(out['cl'][i]),
        'cd': float(out['cd'][i]), 'circulation_m2_s': float(out['circulation_m2_s'][i]),
        'ua_m_s': float(out['ua_m_s'][i]), 'ut_m_s': float(out['ut_m_s'][i]),
        'a': float(out['ua_m_s'][i] / V) if V > 0 else None, 'a_prime': float(-out['ut_m_s'][i] / (omega * rc[i])),
        'loss_factor': 1.0, 'reynolds': float(rho * out['relative_velocity_m_s'][i] * out['chord_m'][i] / mu), 'mach': float(mach[i]),
        'relative_velocity_m_s': float(out['relative_velocity_m_s'][i]), 'd_thrust_n_m': float(out['d_thrust_n_m'][i]),
        'd_torque_nm_m': float(out['d_torque_nm_m'][i]), 'solved': out['converged'],
    } for i in range(rc.size)]
    return {'mode': 'propeller', 'performance': {'thrust_n': T, 'torque_nm': Q, 'power_w': power},
            'operating': {'velocity_m_s': V, 'rpm': float(rpm), 'omega_rad_s': omega, 'tip_speed_m_s': omega * R,
                          'tip_speed_ratio': omega * R / V if V > 0 else None},
            'coefficients': coefficients, 'stations': stations, 'converged': out['converged'], 'solidity': rotor.solidity,
            'warnings': warnings, 'chordwise_circulation_m2_s': out['chordwise_circulation_m2_s'].tolist()}
