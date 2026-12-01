---
name: gear-generator
description: Calculate gears, solve pairs, and check a proposed gearbox with the Gear Generator design tools.
---

# Gear Generator

Open `gear-generator` with SW-Agent's `extension_open`. If the client does not refresh its list, discover the same tools through `extension_tools` and call them through `extension_call`. Ask the user to manage installation, enabling, or removal in SW-Agent's tray.

Use millimetres and degrees. Use `gear_describe` to calculate a gear the user specified and `gear_solve_pair` when the user provides a ratio or centre-distance target and the other inputs. Present proposed options for the user to choose.

Load a box through `gear_box` with `load` or `fromWorkbook`. Use `gear_box_check` for design diagnostics and `gear_kinematics` for speeds and torques. Ask before applying any suggested change to the design. Use `gear_box` with `get` to keep a JSON copy. The preview keeps up to 64 chats' boxes in memory, which may be evicted or lost when the front end restarts.

The design preview has no SolidWorks build, save, place, or mesh tools.
