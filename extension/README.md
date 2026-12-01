# Gear Generator design preview for SW-Agent

This private build provides five gearbox design tools through SW-Agent's extension catalogue. It calculates and checks designs in millimetres and degrees. Each routed chat has its own in-memory box.

- `gear_describe` calculates dimensions and checks one proposed gear.
- `gear_solve_pair` solves a pair from the supplied design targets.
- `gear_box` gets or loads the chat's box or reads an existing workbook.
- `gear_box_check` checks a proposed gearbox and offers changes for the designer to consider.
- `gear_kinematics` calculates speeds and torques for a specified drive.

This preview has no CAD tools. Its manifest carries the existing read-only `part.read` worker entry because SW-Agent's package schema requires a managed worker declaration. No tool in the catalogue submits a worker job or requests a service grant.

Review the package and SHA-256 before any private testing. SW-Agent's tray owns extension installation. The packaged ZIP and licence input are for the private preview workflow described in the repository's `docs/M6-PACKAGING.md`.
