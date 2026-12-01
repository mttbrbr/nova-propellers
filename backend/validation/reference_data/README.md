# Local-only reference data

This directory is intentionally empty in Git. Put acquired experimental and
geometry files here only through the documented validation workflow. Its
contents are ignored because upstream ownership and redistribution terms apply;
they are not covered automatically by Nova's Apache-2.0 source-code license.

## IEA Wind 15-MW reference turbine

`iea15/` holds files of the IEA-15-240-RWT repository (IEA Wind TCP Task 37, Apache-2.0), fetched at pinned
commits and checked against their SHA-256 by `python -m validation.iea15`. Cite: Gaertner E. et al., *Definition
of the IEA 15-Megawatt Offshore Reference Wind Turbine*, NREL/TP-5000-75698, International Energy Agency, 2020.
The case manifest is `validation/cases/iea15_reference_turbine.json`.

## NREL 5-MW reference turbine

`nrel5mw/` holds the ElastoDyn blade, tower and land-based main files of the OpenFAST regression tests
(`OpenFAST/r-test`, Apache-2.0), fetched at a pinned commit by `python -m validation.nrel5mw`. Reference values:
Jonkman J. et al., *Definition of a 5-MW Reference Wind Turbine for Offshore System Development*, NREL/TP-500-38060,
2009, Table 9-1. The case manifest is `validation/cases/nrel5mw_standstill_modes.json`.
