@echo off
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars32.bat" >nul
cd /d "%~dp0"
cl /nologo /O2 /LD /EHsc /utf-8 lrmarco.cpp user32.lib gdi32.lib /link /OUT:lrmarco.dll
