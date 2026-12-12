@echo off
rem Compila setup_dump.c contra una libvorbis oficial (Xiph.Org) y la libogg, con MSVC (32 bits), y genera los
rem encabezados. Las fuentes NO estan en el repositorio: bajalas de https://downloads.xiph.org/releases/vorbis/
rem (libvorbis-1.0.tar.gz ... libvorbis-1.3.1.tar.gz) y https://downloads.xiph.org/releases/ogg/ (libogg-1.1.3).
rem
rem   compilar_setup_dump.bat <carpeta libvorbis-X.Y.Z> <carpeta libogg-1.1.3> <carpeta de salida> [canales frecuencia calidadx100]
rem
rem Ejemplo (el del tutorial): compilar_setup_dump.bat fuentes\libvorbis-1.0.1 fuentes\libogg-1.1.3 generado\1.0.1 1 44100 40
rem Sin los tres ultimos argumentos hace el barrido completo (1-2 canales x 8 frecuencias x calidad -0,20..1,00).
rem Detalle en LEEME.md de esta carpeta.
setlocal
if "%~3"=="" (
  echo uso: %~nx0 ^<libvorbis^> ^<libogg^> ^<salida^> [canales frecuencia calidadx100]
  exit /b 2
)
set "VORBIS=%~f1"
set "OGG=%~f2"
set "SALIDA=%~f3"
set "FUENTE=%~dp0setup_dump.c"
if not exist "%VORBIS%\lib\vorbisenc.c" ( echo no es una libvorbis: %VORBIS% & exit /b 1 )
if not exist "%OGG%\src\framing.c" ( echo no es una libogg: %OGG% & exit /b 1 )
where cl >nul 2>&1
if not errorlevel 1 goto compilar
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto sin_cl
rem La ruta lleva "(x86)": dentro de "for /f" se expande recien al ejecutar (!VSWHERE!) para que el ")" no cierre el bloque.
setlocal EnableDelayedExpansion
for /f "usebackq delims=" %%I in (`call "!VSWHERE!" -latest -products * -property installationPath`) do set "VS=%%I"
endlocal & set "VS=%VS%"
if not defined VS goto sin_cl
call "%VS%\VC\Auxiliary\Build\vcvars32.bat" >nul 2>&1
where cl >nul 2>&1
if not errorlevel 1 goto compilar
:sin_cl
echo falta el compilador de MSVC (cl): abri un "Developer Command Prompt" o instala Visual Studio Build Tools
exit /b 1
:compilar
if not exist "%SALIDA%" mkdir "%SALIDA%"
set "OBJ=%SALIDA%\obj"
if not exist "%OBJ%" mkdir "%OBJ%"
rem _USE_MATH_DEFINES: la libvorbis 1.0 usa M_PI, que MSVC solo define con esa macro.
set "L=%VORBIS%\lib"
pushd "%OBJ%"
cl /nologo /O1 /w /D_USE_MATH_DEFINES /I"%OGG%\include" /I"%VORBIS%\include" /I"%L%" "%FUENTE%" ^
  "%OGG%\src\framing.c" "%OGG%\src\bitwise.c" "%L%\analysis.c" "%L%\bitrate.c" "%L%\block.c" "%L%\codebook.c" ^
  "%L%\envelope.c" "%L%\floor0.c" "%L%\floor1.c" "%L%\info.c" "%L%\lpc.c" "%L%\lsp.c" "%L%\mapping0.c" "%L%\mdct.c" ^
  "%L%\psy.c" "%L%\registry.c" "%L%\res0.c" "%L%\sharedbook.c" "%L%\smallft.c" "%L%\synthesis.c" ^
  "%L%\vorbisenc.c" "%L%\window.c" /Fe"%SALIDA%\setup_dump.exe" > "%SALIDA%\compilacion.log" 2>&1
set "RC=%ERRORLEVEL%"
popd
if not "%RC%"=="0" ( echo fallo la compilacion: ver %SALIDA%\compilacion.log & exit /b 1 )
if "%~4"=="" (
  "%SALIDA%\setup_dump.exe" "%SALIDA%"
) else (
  "%SALIDA%\setup_dump.exe" "%SALIDA%" %4 %5 %6
)
exit /b %ERRORLEVEL%
