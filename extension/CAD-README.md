# Gear Generator for SW-Agent

Install the archive from the Extensions window in the SW-Agent 0.2.0 or newer tray. The Windows frontend uses the system's [Microsoft Visual C++ x64 Redistributable](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist). The design tools calculate gear dimensions, solve pairs, and check a gearbox. The CAD tools use SW-Agent's worker to build parts, place and mesh gears on a shaft layout, check interference and first-save native SolidWorks files.

SW-Agent supplies the authorization for each CAD call. Keep each build in one chat so its box has the required parts, references and jobs. Use an existing output folder for each new set of files and review any first-save requests in the SW-Agent tray. The tools will refuse destinations that already exist.

The installed assembly workflow was qualified on SolidWorks 2024 SP5. It covers the demonstrated parallel mesh and turning placements, with a static interference check. Tool responses report when the requested form, operation or combination falls outside the package's capability record.
