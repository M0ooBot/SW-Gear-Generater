@echo off
REM Build a single double-clickable "Gear Generator v0.3.2.exe" into dist\.
REM Requires: pip install pyinstaller pywin32
REM
REM PyInstaller is run as a module of the Python on PATH rather than as the
REM pyinstaller command: the Windows Store Python installs its Scripts folder
REM off PATH, and there "pyinstaller" is not recognised even when installed.
REM
REM The hidden imports are pywin32's. PyInstaller cannot see them through the
REM lazy import in swcom.py, and without them the SolidWorks link is missing
REM from the build with no error at all -- the app just never finds SolidWorks.
REM
REM If a build misbehaves, drop --windowed first: it swallows import errors, so
REM a failure shows up as a window that never opens.
REM The bundled faces (Libre Franklin, JetBrains Mono) are registered privately
REM at launch. The folder is carried whether or not the .ttf files are in it: a
REM build without them falls back to Segoe UI and Consolas, which is a design
REM the window is meant to survive, not a failure.
REM
REM "build.bat mcp" builds the gear tools' MCP server instead (PLAN-MCP M5), as
REM dist\gear-generator-mcp.exe, the front end's name in SW-Agent's extension
REM manifest (SPEC/09 X4). With no argument the desktop app is built, as always.
REM The server speaks MCP on stdin and stdout, so it is a console program, never
REM --windowed. It needs no pywin32 in either mode: the design tools touch no
REM SolidWorks, and --live reaches SW-Agent's pipe through ctypes. So COM, Tk and
REM the desktop's SolidWorks layer are left out by name, and a build that still
REM wanted one of them would fail at run time rather than carry it.
REM tests\test_mcp_exe.py checks a built exe: set GEAR_GENERATOR_MCP_EXE to it.
if /i "%~1"=="mcp" (
    python -m PyInstaller --onefile --console --name "gear-generator-mcp" ^
        --paths src ^
        --exclude-module pythoncom ^
        --exclude-module pywintypes ^
        --exclude-module win32com ^
        --exclude-module win32api ^
        --exclude-module win32con ^
        --exclude-module win32timezone ^
        --exclude-module tkinter ^
        --exclude-module _tkinter ^
        --exclude-module gear_generator.swcom ^
        --exclude-module gear_generator.swbuild ^
        --exclude-module gear_generator.gui ^
        --exclude-module gear_generator.workbook_gui ^
        mcp_main.py
) else (
    python -m PyInstaller --onefile --windowed --name "Gear Generator v0.3.2" ^
        --paths src ^
        --add-data "src\gear_generator\assets\fonts;assets/fonts" ^
        --hidden-import pythoncom ^
        --hidden-import pywintypes ^
        --hidden-import win32com.client.dynamic ^
        --hidden-import win32timezone ^
        main.py
)
