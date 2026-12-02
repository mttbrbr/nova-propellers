"""Propeller lifting-line theory: a vortex-lattice lifting line with helical trailing vortices.

Each blade is a lifting line from the hub to the tip, divided into M horseshoe panels (cosine spacing, finer at both
ends). A panel carries the circulation Γ_m on its bound segment and sheds two trailing vortices, ∓Γ_m, from its ends
r_v,m and r_v,m+1; the trailers of the Z blades are helices of constant pitch angle β_w. The velocity a set of Z
semi-infinite helices induces on the key blade is given in closed form by Wrench's asymptotic formulae (Wrench 1957);
the bound vortices induce nothing on the key blade by symmetry. On the control points r_c,n (cosine midpoints)

    u_a,n = Σ_m UA_nm Γ_m,    u_t,n = Σ_m UT_nm Γ_m,
    V*_n = √((V_A + u_a)² + (ωr − u_t)²) with u_t pointing against ωr for a propeller (u_t < 0 in the table below),
    tan β_i = (V_A + u_a)/(ωr + u_t)                                   — hydrodynamic pitch angle,

and the moderately loaded wake is aligned with the flow: the trailers seen from each control point have the
hydrodynamic pitch of that point (Lerbs 1952), 2π r_c tan β_i.
Forces follow Kutta–Joukowski with the section drag added (Kerwin & Hadler 2010, ch. 5):

    T = ρZ Σ [Γ (ωr + u_t) − ½ V*² c C_D sin β_i] Δr,   Q = ρZ Σ [Γ (V_A + u_a) + ½ V*² c C_D cos β_i] r Δr.

Two problems are solved on the same lattice:

* analysis — a given blade (chord, pitch angle, section polar): Γ = ½ V* c C_L(θ − β_i) solved by relaxed iteration;
* design   — the circulation that delivers a thrust with the least torque (Lerbs–Betz optimum, variational method of
  Coney 1989): stationarity of Q + λ(T − T_req) in Γ is linear in Γ for a fixed multiplier λ, and λ is found by a 1-D
  root search on the thrust. The pitch of the blade then follows from the design lift coefficient of each section.

The hub carries image vortices (it acts nearly as a wall; hub_image=False makes it a free end), the blades have no skew or rake, and there is no lifting-surface
correction: sections are taken as 2-D, so a blade whose camber already includes the lifting-surface correction (as built
propellers do) gives too much lift in analysis — DTMB 4119 at its design point: K_T +40 % against the experiment while
the efficiency is within 1 %; the design mode, where thrust is prescribed, matches torque and efficiency within 3 %
(docs/technical/marine-propellers.md).

References: J. E. Kerwin and J. B. Hadler, Principles of Naval Architecture — Propulsion, SNAME 2010; J. W. Wrench,
The calculation of propeller induction factors, DTMB Report 1116, 1957; W. B. Coney, A method for the design of a class
of optimum marine propulsors, PhD thesis, MIT 1989; H. W. Lerbs, Moderately loaded propellers with a finite number of
blades and an arbitrary distribution of circulation, Trans. SNAME 60, 1952.
"""
import math

import numpy as np

MIN_TAN = 0.02  # smallest wake pitch (β_w ≈ 1.1°): below it the helices are flatter than any propeller wake


def wrench(rc, rv, tan_bw, blades):
    """Axial and tangential velocity per unit circulation induced on the key blade at radius rc by `blades`
    semi-infinite helical vortices of radius rv and pitch angle atan(tan_bw) starting on the lifting line (Wrench 1957).
    Broadcasts over its array arguments. The tangential component is positive in the direction of rotation of a
    propeller whose bound circulation is positive (the induced swirl seen by the blade, Kerwin's u_t sign follows by
    the horseshoe differences in `influence`)."""
    rc, rv, tan_bw = np.broadcast_arrays(np.asarray(rc, float), np.asarray(rv, float), np.asarray(tan_bw, float))
    Z = float(blades)
    y = rc / (rv * tan_bw)
    y0 = 1.0 / tan_bw
    s, s0 = np.sqrt(1 + y**2), np.sqrt(1 + y0**2)
    U = np.exp(np.clip(Z * (np.log(y0 * (s - 1)) - np.log(y * (s0 - 1)) + s - s0), -700.0, 700.0))
    factor = ((1 + y0**2) / (1 + y**2)) ** 0.25
    series = ((9 * y0**2 + 2) / (1 + y0**2) ** 1.5 + (3 * y**2 - 2) / (1 + y**2) ** 1.5) / (24 * Z)
    inside = rc < rv
    with np.errstate(divide='ignore', invalid='ignore', over='ignore'):
        F1 = -factor / (2 * Z * y0) * (U / (1 - U) + series * np.log1p(U / (1 - U)))
        F2 = factor / (2 * Z * y0) * (1 / (U - 1) - series * np.log1p(1 / (U - 1)))
        ua = np.where(inside, Z / (4 * math.pi * rc) * (y - 2 * Z * y * y0 * F1), -Z**2 / (2 * math.pi * rc) * y * y0 * F2)
        ut = np.where(inside, Z**2 / (2 * math.pi * rc) * y0 * F1, Z / (4 * math.pi * rc) * (1 + 2 * Z * y0 * F2))
    return ua, ut


def lattice(hub_radius_m, tip_radius_m, panels):
    """Cosine-spaced vortex points (panel ends, M + 1) and control points (M), denser at the hub and the tip."""
    if not 4 <= panels <= 80:
        raise ValueError('The lifting line needs 4–80 panels')
    rh, R = float(hub_radius_m), float(tip_radius_m)
    i = np.arange(panels + 1)
    rv = rh + (R - rh) * (1 - np.cos(math.pi * i / panels)) / 2
    rc = rh + (R - rh) * (1 - np.cos(math.pi * (np.arange(panels) + 0.5) / panels)) / 2
    return rv, rc


def influence(rc, rv, tan_bi, blades, hub_radius_m=None):
    """Horseshoe influence matrices UA, UT (N control points × M panels): the panel m trails +Γ at r_v,m+1 and −Γ at
    r_v,m. Following Lerbs, the trailers seen from a control point are helices with the hydrodynamic pitch of that
    point, 2π r_c tan β_i(r_c): at the trailer radius r_v their pitch angle is tan β_w = r_c tan β_i / r_v.
    With a hub radius, every trailer has an image of opposite strength inside the hub at r_h²/r_v with the same pitch
    (Kerwin & Hadler 2010): the hub becomes nearly a wall and the trailer shed at the hub cancels with its image."""
    rc = np.asarray(rc, float)[:, None]
    rv = np.asarray(rv, float)[None, :]
    pitch = rc * np.maximum(np.asarray(tan_bi, float)[:, None], MIN_TAN)
    ua, ut = wrench(rc, rv, pitch / rv, blades)
    if hub_radius_m:
        image = hub_radius_m**2 / rv
        ia, it = wrench(rc, image, pitch / image, blades)
        ua, ut = ua - ia, ut - it
    return ua[:, 1:] - ua[:, :-1], ut[:, 1:] - ut[:, :-1]


def _forces(rho, Z, rc, dr, gamma, VA, omega, ua, ut, chord, cd):
    Va, Vt = VA + ua, omega * rc + ut
    W2 = Va**2 + Vt**2
    beta = np.arctan2(Va, Vt)
    drag = 0.5 * W2 * chord * cd
    dT = rho * Z * (gamma * Vt - drag * np.sin(beta))
    dQ = rho * Z * (gamma * Va + drag * np.cos(beta)) * rc
    return float(np.sum(dT * dr)), float(np.sum(dQ * dr)), dT, dQ, np.sqrt(W2), beta


def _profile(wake_profile, rc, R):
    """Axial inflow V_A(r)/V_A from a radial wake profile [(r/R, ratio), ...], scaled to a volumetric mean of 1."""
    if not wake_profile:
        return np.ones_like(rc)
    rows = sorted((float(x), float(v)) for x, v in wake_profile)
    if len(rows) < 2 or any(v <= 0 for _, v in rows):
        raise ValueError('The radial wake profile needs at least two positive points')
    x, v = np.array(rows).T
    ratio = np.interp(rc / R, x, v)
    return ratio / (np.sum(ratio * rc) / np.sum(rc))


def analyse(*, blades, tip_radius_m, hub_radius_m, radius_m, chord_m, pitch_angle_deg, section, rho, viscosity,
            advance_speed_m_s, rpm, panels=20, wake_profile=None, hub_image=True, relax=1.0, max_iterations=100, tolerance=1e-8):
    """Lifting-line analysis of a given blade. `radius_m`, `chord_m`, `pitch_angle_deg` describe the blade on any
    stations (interpolated onto the lattice); `section(alpha_deg, reynolds, r)` returns (C_L, C_D)."""
    Z, R, rh = int(blades), float(tip_radius_m), float(hub_radius_m)
    omega = 2 * math.pi * float(rpm) / 60
    VA_mean = float(advance_speed_m_s)
    if omega <= 0 or VA_mean < 0:
        raise ValueError('The lifting line needs a positive shaft speed and a non-negative advance speed')
    rv, rc = lattice(rh, R, panels)
    dr = np.diff(rv)
    hub = rh if hub_image and rh > 0 else None
    chord = np.interp(rc, radius_m, chord_m)
    theta = np.radians(np.interp(rc, radius_m, pitch_angle_deg))
    VA = VA_mean * _profile(wake_profile, rc, R)
    geometric = np.arctan2(VA, omega * rc)

    def evaluate(gamma, load, ua, ut):
        """Induced velocities (UA, UT)Γ with the wake aligned to them (inner fixed point from (ua, ut)), and the residual
        R(Γ) = Γ − ½ V* c C_L(θ_s − β_i) for the blade pitch θ_s = β + s (θ − β) at the loading step s. None for a state
        without an attached physical flow."""
        pitch = geometric + load * (theta - geometric)
        for _ in range(80):
            beta = np.arctan2(VA + ua, np.maximum(omega * rc + ut, 1e-6 * omega * R))
            UA, UT = influence(rc, rv, np.tan(beta), Z, hub)
            new_ua, new_ut = UA @ gamma, UT @ gamma
            done = np.max(np.abs(new_ua - ua)) + np.max(np.abs(new_ut - ut)) < 1e-9 * omega * R
            ua, ut = 0.3 * ua + 0.7 * new_ua, 0.3 * ut + 0.7 * new_ut
            if done or not (np.all(np.isfinite(ua)) and np.all(np.isfinite(ut))):
                break
        Va, Vt = VA + ua, omega * rc + ut
        if not (np.all(np.isfinite(Va)) and np.all(np.isfinite(Vt))) or np.any(Vt <= 0) or np.any(Va <= -0.5 * omega * rc):
            return None
        beta, W = np.arctan2(Va, Vt), np.hypot(Va, Vt)
        alpha = np.degrees(pitch - beta)
        if np.any(np.abs(alpha) > 45):  # the inflow turned past any blade section: not the propeller branch
            return None
        reynolds = rho * W * chord / viscosity
        cl = np.asarray(section(alpha, reynolds, rc)[0], float)
        return {'ua': ua, 'ut': ut, 'beta': beta, 'W': W, 'UA': UA, 'UT': UT, 'alpha': alpha,
                'reynolds': reynolds, 'residual': gamma - 0.5 * W * chord * cl}

    scale = max(VA_mean, 0.1 * omega * R) * R

    def solve(gamma, current, load):
        """Newton on R(Γ) at the loading step s: ∂R/∂Γ ≈ I + ½ c C_L,α (cos β UA − sin β UT) with the current wake;
        backtracking keeps the residual decreasing and the flow physical."""
        for _ in range(max_iterations):
            alpha, reynolds, beta = current['alpha'], current['reynolds'], current['beta']
            slope = (np.asarray(section(alpha + 0.25, reynolds, rc)[0], float)
                     - np.asarray(section(alpha - 0.25, reynolds, rc)[0], float)) / math.radians(0.5)
            jacobian = np.eye(rc.size) + (0.5 * chord * slope)[:, None] * (np.cos(beta)[:, None] * current['UA']
                                                                           - np.sin(beta)[:, None] * current['UT'])
            try:
                step = -np.linalg.solve(jacobian, current['residual'])
            except np.linalg.LinAlgError:
                step = -current['residual']
            norm, factor = np.linalg.norm(current['residual']), relax
            for _ in range(16):
                candidate = evaluate(gamma + factor * step, load, current['ua'], current['ut'])
                if candidate is not None and np.linalg.norm(candidate['residual']) < norm * (1 - 1e-4 * factor):
                    break
                factor *= 0.5
            else:
                return gamma, current, bool(np.max(np.abs(current['residual'])) < 1e-6 * scale)
            gamma, current = gamma + factor * step, candidate
            if np.max(np.abs(current['residual'])) < tolerance * scale:
                return gamma, current, True
        return gamma, current, False

    # Continuation on the blade pitch: at s = 0 the sections meet the undisturbed flow at zero incidence (lightly loaded);
    # s grows to 1 in steps that halve when Newton fails, so far off design the solution stays on the attached branch
    # instead of starting from a stalled blade.
    zero = np.zeros_like(rc)
    gamma, current = zero, evaluate(zero, 0.0, zero, zero)
    if current is None:
        raise ValueError('The lifting line found no attached flow at this operating point')
    gamma, current, converged = solve(gamma, current, 0.0)
    load = 0.0
    increment = 0.5
    while load < 1.0 and converged:
        target = min(1.0, load + increment)
        start = evaluate(gamma, target, current['ua'], current['ut'])
        result = solve(gamma, start, target) if start is not None else (gamma, current, False)
        if result[2]:
            gamma, current, _ = result
            load, increment = target, min(increment * 1.5, 0.5)
        elif increment > 1 / 128:
            increment /= 2
        else:
            if start is not None:
                gamma, current, _ = result
            converged = False
    if load < 1.0:
        converged = False
        current = evaluate(gamma, 1.0, current['ua'], current['ut']) or current
    ua, ut = current['ua'], current['ut']
    reynolds = current['reynolds']
    alpha = np.degrees(theta - current['beta'])
    cl, cd = (np.asarray(v, float) for v in section(alpha, reynolds, rc))
    T, Q, dT, dQ, W, beta = _forces(rho, Z, rc, dr, gamma, VA, omega, ua, ut, chord, cd)
    return {'radius_m': rc, 'dr_m': dr, 'circulation_m2_s': gamma, 'ua_m_s': ua, 'ut_m_s': ut, 'beta_i_rad': beta,
            'relative_velocity_m_s': W, 'alpha_deg': alpha, 'cl': cl, 'cd': cd, 'reynolds': reynolds,
            'chord_m': chord, 'advance_speed_m_s': VA, 'd_thrust_n_m': dT, 'd_torque_nm_m': dQ,
            'thrust_n': T, 'torque_nm': Q, 'omega_rad_s': omega, 'converged': converged}


def optimum(*, blades, tip_radius_m, hub_radius_m, rho, advance_speed_m_s, rpm, thrust_n, panels=20, wake_profile=None,
            chord=None, drag_coefficient=0.0, hub_image=True, max_iterations=150, tolerance=1e-7):
    """Optimum circulation for a required thrust (least torque), with the wake aligned to the induced flow.
    `chord(r)` and `drag_coefficient` (a number or one value per control point) add the section drag to thrust and
    torque; the drag does not enter the variation (Coney's method keeps it as a correction)."""
    Z, R, rh = int(blades), float(tip_radius_m), float(hub_radius_m)
    omega = 2 * math.pi * float(rpm) / 60
    VA_mean, T_req = float(advance_speed_m_s), float(thrust_n)
    if omega <= 0 or VA_mean <= 0 or T_req <= 0:
        raise ValueError('The optimum circulation needs positive advance speed, shaft speed and thrust')
    rv, rc = lattice(rh, R, panels)
    dr = np.diff(rv)
    hub = rh if hub_image and rh > 0 else None
    VA = VA_mean * _profile(wake_profile, rc, R)
    c = np.zeros_like(rc) if chord is None else np.asarray(chord(rc), float)
    cd = np.broadcast_to(np.asarray(drag_coefficient, float), rc.shape).copy()
    D, Dr = np.diag(dr), np.diag(rc * dr)
    gamma, ua, ut = np.zeros_like(rc), np.zeros_like(rc), np.zeros_like(rc)
    lam_ref = -VA_mean / omega
    converged, multiplier = False, lam_ref

    def circulation(lam, UA, UT):
        A = Dr @ UA + UA.T @ Dr + lam * (D @ UT + UT.T @ D)
        b = Dr @ VA + lam * D @ (omega * rc)
        return np.linalg.solve(A, -b)

    for _ in range(max_iterations):
        beta = np.arctan2(VA + ua, omega * rc + ut)
        UA, UT = influence(rc, rv, np.tan(beta), Z, hub)

        def excess(s):
            g = circulation(lam_ref * (1 + s), UA, UT)
            return _forces(rho, Z, rc, dr, g, VA, omega, UA @ g, UT @ g, c, cd)[0] - T_req

        hi = 0.05
        while excess(hi) < 0:
            hi *= 2
            if hi > 1e3:
                raise ValueError('No circulation delivers the required thrust: the loading is too high for the lifting line')
        lo = 0.0
        for _ in range(80):  # bisection on the multiplier: thrust grows monotonically with |λ|
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if excess(mid) < 0 else (lo, mid)
        multiplier = lam_ref * (1 + 0.5 * (lo + hi))
        new = circulation(multiplier, UA, UT)
        change = np.max(np.abs(new - gamma))
        gamma, ua, ut = new, UA @ new, UT @ new
        for _ in range(40):  # align the wake with the induced velocities of the new circulation
            beta = np.arctan2(VA + ua, np.maximum(omega * rc + ut, 1e-6 * omega * R))
            A_, T_ = influence(rc, rv, np.tan(beta), Z, hub)
            new_ua, new_ut = A_ @ gamma, T_ @ gamma
            settled = np.max(np.abs(new_ua - ua)) + np.max(np.abs(new_ut - ut)) < 1e-9 * omega * R
            ua, ut = 0.3 * ua + 0.7 * new_ua, 0.3 * ut + 0.7 * new_ut
            if settled:
                break
        if change < tolerance * VA_mean * R:
            converged = True
            break
    T, Q, dT, dQ, W, beta = _forces(rho, Z, rc, dr, gamma, VA, omega, ua, ut, c, cd)
    return {'radius_m': rc, 'dr_m': dr, 'circulation_m2_s': gamma, 'ua_m_s': ua, 'ut_m_s': ut, 'beta_i_rad': beta,
            'relative_velocity_m_s': W, 'advance_speed_m_s': VA, 'd_thrust_n_m': dT, 'd_torque_nm_m': dQ,
            'thrust_n': T, 'torque_nm': Q, 'omega_rad_s': omega, 'multiplier': multiplier, 'converged': converged}


def design_pitch(solution, section, rho, viscosity, chord_m, tip_radius_m, alpha_range=(-8.0, 14.0)):
    """Pitch angle of each section that gives the circulation of the solution: C_L = 2Γ/(V* c), the angle of attack
    from the section polar, θ = β_i + α, and the pitch ratio P/D = π (r/R) tan θ."""
    rc, W, gamma = solution['radius_m'], solution['relative_velocity_m_s'], solution['circulation_m2_s']
    chord = np.asarray(chord_m, float)
    cl_design = 2 * gamma / (W * chord)
    reynolds = rho * W * chord / viscosity
    alpha = np.empty_like(rc)
    grid = np.arange(alpha_range[0], alpha_range[1] + 1e-9, 0.05)
    for i in range(rc.size):
        cl, _ = section(grid, np.full_like(grid, reynolds[i]), np.full_like(grid, rc[i]))
        cl = np.asarray(cl, float)
        last = int(np.argmax(cl))  # the attached branch: rising up to the maximum lift
        first = last
        while first > 0 and cl[first - 1] < cl[first]:
            first -= 1
        if not cl[first] <= cl_design[i] <= cl[last]:
            raise ValueError(f'Design lift coefficient {cl_design[i]:.2f} at r/R = {rc[i] / tip_radius_m:.3f} is outside the '
                             'attached range of the section: widen the blades or lower the loading')
        alpha[i] = np.interp(cl_design[i], cl[first:last + 1], grid[first:last + 1])
    theta = solution['beta_i_rad'] + np.radians(alpha)
    return {'cl_design': cl_design, 'alpha_deg': alpha, 'pitch_angle_deg': np.degrees(theta),
            'pitch_ratio': math.pi * rc / tip_radius_m * np.tan(theta)}


def rotor_result(rotor, fluid, *, velocity_m_s, rpm, panels=20, wake_profile=None):
    """Lifting-line analysis of an AxialRotor in the format of the blade-element result (performance, operating,
    coefficients, stations), so the marine assessment and the self-propulsion matching use either model."""
    R = rotor.tip_radius_m
    theta = rotor.twist_deg + rotor.pitch_deg
    rho, mu = fluid.density_kg_m3, fluid.viscosity_pa_s
    out = analyse(blades=rotor.blades, tip_radius_m=R, hub_radius_m=rotor.hub_radius_m, radius_m=rotor.radius_m,
                  chord_m=np.maximum(rotor.chord_m, 1e-4 * R), pitch_angle_deg=theta, section=rotor.section, rho=rho,
                  viscosity=mu, advance_speed_m_s=velocity_m_s, rpm=rpm, panels=panels, wake_profile=wake_profile)
    T, Q, omega = out['thrust_n'], out['torque_nm'], out['omega_rad_s']
    power = Q * omega
    n, D, V = rpm / 60, 2 * R, float(velocity_m_s)
    coefficients = {'KT': T / (rho * n**2 * D**4), 'KQ': Q / (rho * n**2 * D**5), 'CP_prop': power / (rho * n**3 * D**5)}
    if V > 0:
        coefficients.update(J=V / (n * D), CT=T / (0.5 * rho * math.pi * R**2 * V**2))
    coefficients['efficiency'] = T * V / power if V > 0 and power > 0 else None
    warnings = [] if out['converged'] else ['The lifting-line circulation did not converge; last iterate used']
    if getattr(rotor.section, 'synthetic', False):
        warnings.append(f'Synthetic demonstration section polar ({rotor.section.name})')
    rc = out['radius_m']
    mach = out['relative_velocity_m_s'] / fluid.speed_of_sound_m_s
    stations = [{
        'r_over_R': round(float(rc[i] / R), 5), 'radius_m': float(rc[i]), 'chord_m': float(out['chord_m'][i]),
        'phi_deg': float(np.degrees(out['beta_i_rad'][i])), 'alpha_deg': float(out['alpha_deg'][i]), 'cl': float(out['cl'][i]),
        'cd': float(out['cd'][i]), 'circulation_m2_s': float(out['circulation_m2_s'][i]),
        'ua_m_s': float(out['ua_m_s'][i]), 'ut_m_s': float(out['ut_m_s'][i]),
        'a': float(out['ua_m_s'][i] / V) if V > 0 else None, 'a_prime': float(-out['ut_m_s'][i] / (omega * rc[i])),
        'loss_factor': 1.0, 'reynolds': float(out['reynolds'][i]), 'mach': float(mach[i]),
        'relative_velocity_m_s': float(out['relative_velocity_m_s'][i]), 'd_thrust_n_m': float(out['d_thrust_n_m'][i]),
        'd_torque_nm_m': float(out['d_torque_nm_m'][i]), 'solved': out['converged'],
    } for i in range(rc.size)]
    return {'mode': 'propeller', 'performance': {'thrust_n': T, 'torque_nm': Q, 'power_w': power},
            'operating': {'velocity_m_s': V, 'rpm': float(rpm), 'omega_rad_s': omega, 'tip_speed_m_s': omega * R,
                          'tip_speed_ratio': omega * R / V if V > 0 else None},
            'coefficients': coefficients, 'stations': stations, 'converged': out['converged'], 'solidity': rotor.solidity,
            'warnings': warnings}


def design_rotor(rotor, fluid, *, thrust_n, advance_speed_m_s, rpm, panels=20, wake_profile=None):
    """Optimum circulation for a thrust with the chord and section polar of a rotor, and the pitch distribution that
    realises it. The drag of each section is taken first at the minimum of its polar, then at the design angle of
    attack (two passes)."""
    R, rh = rotor.tip_radius_m, rotor.hub_radius_m
    rho, mu = fluid.density_kg_m3, fluid.viscosity_pa_s
    chord = lambda r: np.interp(r, rotor.radius_m, np.maximum(rotor.chord_m, 0.02 * R))  # noqa: E731
    omega = 2 * math.pi * float(rpm) / 60
    _, rc = lattice(rh, R, panels)
    W0 = np.hypot(float(advance_speed_m_s), omega * rc)
    grid = np.arange(-6.0, 10.01, 0.25)
    cd = np.array([float(np.min(rotor.section(grid, np.full_like(grid, rho * W0[i] * chord(rc[i]) / mu), np.full_like(grid, rc[i]))[1]))
                   for i in range(rc.size)])
    common = dict(blades=rotor.blades, tip_radius_m=R, hub_radius_m=rh, rho=rho, advance_speed_m_s=advance_speed_m_s, rpm=rpm,
                  thrust_n=thrust_n, panels=panels, wake_profile=wake_profile, chord=chord)
    solution = optimum(**common, drag_coefficient=cd)
    blade = design_pitch(solution, rotor.section, rho, mu, chord(solution['radius_m']), R)
    reynolds = rho * solution['relative_velocity_m_s'] * chord(rc) / mu
    cd = np.asarray(rotor.section(blade['alpha_deg'], reynolds, rc)[1], float)
    solution = optimum(**common, drag_coefficient=cd)
    blade = design_pitch(solution, rotor.section, rho, mu, chord(solution['radius_m']), R)
    ideal = optimum(**{**common, 'chord': None}, drag_coefficient=0.0)
    return solution, blade, cd, ideal

