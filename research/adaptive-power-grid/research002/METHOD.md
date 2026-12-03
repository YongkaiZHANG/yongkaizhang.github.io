# Paired-rail DC formulation

## Circuit, units and invariant

For an oriented branch e=(u,v), the incidence row aₑ has +1 at u and −1 at v, positive current flows from u to v, voltage is in V, conductance in S, and injection into a node is positive in A. An ideal workload from local VDD to local VSS stamps −I on VDD and +I on VSS. The invariant is current balance on every free node, with observed differential voltage and signed branch currents recovered from the same state.

Let B contain the incidence rows, W=diag(g), and K=BᵀWB. For fixed source voltages vₛ and injection J(z)=j₀+J_z z, solve

```text
K_ff v_f(z) = J_f(z) − K_fs v_s.
i(z) = W B v(z).
```

A positive conductance graph is connected to its reference on every passive component. For a test vector zero on the fixed nodes, xᵀKx=Σₑ gₑ(x_u−x_v)². It vanishes only if each connected component is constant and therefore zero. This proves positive definiteness of the free block. A node without a known reference is rejected. Fixed rails provide the difference between source-to-network and sink-to-source currents, and ideal inter-rail loads are balanced.

## Exact export and composition

For an IP in isolation, split its resistor K and the signed injections at ports p and internal nodes i. The same energy argument makes K_ii invertible when every internal component has a path to at least one port. An isolated passive block’s K and its Schur matrix may be singular, with one constant null vector per passive component represented at the ports. Two resistor-disconnected rails yield two constant vectors even with balanced ideal current transfers. No conductance path is created by a fixed current source.

```text
v_i = solve(K_ii, J_i − K_ip v_p)
    = A_i v_p + Q_i [1,z]ᵀ
A_i = −solve(K_ii, K_ip),   Q_i = solve(K_ii, [j0_i,Jz_i])
S = K_pp + K_pi A_i
η = K_pi Q_i − [j0_p,Jz_p]
q_into_IP = S v_p + η [1,z]ᵀ.
```

The sign of the port term follows from the port equation K_pp v_p+K_pi v_i=J_p+q. If T selects the top-level node at each port, stamp TᵀST and subtract Tᵀη from the top-level load coefficients. A top-level consumer needs port indices, the exported coefficients and a trusted expected fingerprint, not internal resistor values. Entire relative voltage and current recovery rows are evaluated after the top solve using the same z for all IPs. The cache key is the resistive IP, load coefficient basis/order and observation/limit definition, plus the top-level port mapping for the assembled contribution. A load recharacterization is a different fingerprint. Changing top widths does not alter that export. The fingerprint detects revision mismatch, not malicious tampering or confidentiality leakage. Exact numerical coefficients may expose internal behavior.

With paired port voltages V₊ and V₋, a fixed inter-rail sink I and series resistances R₊,R₋, q=(I,−I) for any pair of series values, while the internal differential is V₊−V₋−I(R₊+R₋). Similarly two equal 2R parallel paths and a pair (4R/3,4R) have the same equivalent R but split current (1/2,1/2) versus (3/4,1/4). A limit of 0.6I on an affected path distinguishes their safety even when recovered load voltage is identical. A total current split uniformly across pins loses additional information about path demand and redistribution.

## Exact fixed-design robust support

The fixture declares z in a bounded two-dimensional polygon with 0≤z₁≤1, 0≤z₂≤1, z₁+z₂≤1.25. For fixed K, each observation is affine, m(z)=m₀+m_zᵀz. Its worst value is m₀ + max(m_zᵀz subject to Cz≤d), achieved at some vertex. The evaluator enumerates feasible pairwise boundary intersections once and checks all rows at all five vertices, recording the maximizer. Direct HiGHS support solves independently check selected rows and witnesses. IR checks use each load’s VDD−VSS. Both signs of each current are separate rows. This is continuous robust verification in current space at one fixed conductance choice. There is no continuous resistance-variation, voltage-dependent load, dynamic droop, or electrothermal guarantee.

## Checked redundancy on a joint domain

Let x=(v_p,z). Retain C_z and the internal voltage constraints as permanent rows Ax≤b, plus a declared port/workload box [l,u]. For a candidate limit fᵀx≤h, HiGHS proposes nonnegative weights λ. If δ=f−Aᵀλ, then

```text
fᵀx = λᵀAx + δᵀx
     ≤ λᵀb + Σ_i max(δ_i l_i, δ_i u_i).
```

The upper bound is recomputed in rational arithmetic from the stored binary coefficients and accepted only with strict margin below h. Consequently the result does not rely on an LP feasibility or dual residual tolerance alone. Because the permanent rows never leave the set, certificates cannot circularly justify deletion. The guarantee is for the exported affine model. At application time evaluate all vertex images (v_p(z),z) against the declared box before using contracted rows. Convexity covers the rest of the workload polygon. Outside the box, request full recovery. The experiment keeps a verifiable ledger of weights and bounds and checks the compressed decisions on three realized port maps. These three cases are demonstrations of use, not the proof of redundancy.

## Discrete physical resource model

M1 horizontal and M2 vertical centerlines use a 12 µm pitch. Identical rail lattices are offset by 5 µm in both axes. With a catalog maximum of 3 µm, parallel conductors have at least 2 µm edge gap across the closest tracks. Blockages are synthetic rectangles around excluded sites. A plane crossing conducts only at an explicit via between the layers of the same rail. Extended metal ends enclose cuts and introduce pairwise overlap only along adjacent collinear segments. The checker reads rectangles and cuts, reconstructs the intended same-layer edge endpoints and vias, tests catalog membership, enclosure, obstacle intersection, legal spaces, rail isolation and connectivity to a rail source. It recognizes the generated lattice family and does not infer a process design rule deck.

For a wire with width w, length L and sheet resistance R□, use g=w/(R□L) and capacity κw in A. For n via cuts, use g=n/R_cut and capacity nI_cut. Costs sum layer-weighted union metal area and n times a via resource weight expressed in equivalent µm². Collinear overlaps on a layer subtract the smaller adjacent width times the common extension length. Distinct layers are separate resources. Internal block conductors enter electrical checks only. The geometry is dedicated routing within the declared lattice, not a physical extraction of the IP internals.

## Sensitivity and search

Let x_e denote physical width or cut count and a denote the branch incidence restricted to free nodes. Differentiating the full voltage equation at fixed sources gives K_ff dv_f/dx = −(dg/dx) a Δv, where Δv includes both absolute endpoint voltages. For an observation r with voltage gradient c, solve K_ffᵀλ=c_f. Then

```text
dr/dx = (∂r/∂x)_v − (dg/dx)(aᵀλ)Δv
d(gΔv)/dx = (dg/dx)Δv + g·d(Δv)/dx
∂(sign·gΔv/cap)/∂x |_v = sign·Δv·[(dg/dx)/cap − g·(dcap/dx)/cap²].
```

For linear capacity and conductance in the same variable the two direct terms in the last expression cancel, but redistribution remains. For a different capacity rule they need not cancel. A point on a piecewise-smooth maximum uses the active workload vertex; a finite edit can change the active vertex or the limiting row. The optimizer uses the worst observation and the mean of the top twelve positive normalized row–vertex violations as a monotone repair merit. Ranks use currently critical rows, or absolute current/current utilization as comparison heuristics, then exact re-solves reject any non-improvement. At feasibility it accepts strictly lower exact cost while preserving every constraint. The topology phase considers whole-edge removal or catalog-level activation under a separate probe budget with full geometry checks. A same-budget continuation with width-only moves controls for extra probes. Accepted states cannot cycle because the rounded lexicographic acceptance order strictly improves and evaluated catalog states are deduplicated.

Uniform enumeration tries the nine combinations of common metal width level and common via cut level. Local-search variants use that same start, or the same intentionally weakened via in the reinforcement experiment. Small exhaustive enumeration changes five catalog elements of the full 8×8 mesh, holds others fixed, and certifies only that restricted domain. A budget-exhausted or stalled search that still violates a limit is unresolved. A separate local KCL cut provides a true infeasibility certificate for the overconstrained negative fixture.

## Computational accounting

IP preprocessing solves an interior block for p+3 RHS and stores O(p² + (n_i + e_i)p) dense contributions and recovery coefficients, with mode width fixed here to three. A repeated top solve factors its sparse grounded matrix once and applies the factors to all three RHS. A flat candidate also factors once for those three RHS. Factor fill depends on topology and ordering and is measured rather than bounded by a universal mesh runtime. SuperLU COLAMD is used consistently in the paired comparison. Symbolic partition/refactorization reuse across candidates and low-rank updates are outside this baseline. Runtime includes stamping, connectivity, factorization, solving, and full observation recovery. Measurements count sparse matrix and LU storage and separate exported array bytes. These counts omit Python/process overhead and transient workspaces.
