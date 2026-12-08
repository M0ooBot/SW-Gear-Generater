---
name: gear-generator
description: Calculate gear dimensions and build a qualified parallel gearbox through SW-Agent.
---

Use millimetres and degrees. Use `gear_box` to load the shaft and gear design and `gear_box_check` to check it. Use `gear_assembly` to create the layout, then build the gears with `gear_make`. Use `gear_save` with `frame: true` and the gear IDs to first-save the layout and both parts into an existing output folder. After the save completes, place the gears with `gear_place`, follow with `gear_mesh`, and use `gear_check` for interference. First-save the resulting assembly with `gear_save` and `assembly: true`.

Keep the workflow in one chat. SW-Agent authorizes CAD calls as it routes them. Poll a pending routed call with `sw_change`. When a completed tool reply has a pending inner `jobId`, poll it with `gear_job` to apply its result to the chat's box. Review any first-save request in SW-Agent's tray.
