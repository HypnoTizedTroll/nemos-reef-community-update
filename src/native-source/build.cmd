@echo off
rem Builds nemo_native_alloc.dll from nemo_native_alloc.c (KL local package, NEMO_FIX_NATIVE_ALLOC).
rem Players do not need this: the built DLL ships in client\.deps and the module checks its SHA-256.
rem Needs Visual Studio 2022 Build Tools (C++). Static C runtime (/MT): the DLL needs nothing installed.
rem /Brepro makes the output depend only on the source and the compiler, so a rebuild gives the same SHA-256.
rem Usage: build.cmd [output folder]   (default: ..\.deps next to this folder)
setlocal
set "HERE=%~dp0"
set "OUT=%~1"
if "%OUT%"=="" set "OUT=%HERE%..\.deps"
set "PATH=C:\Program Files (x86)\Microsoft Visual Studio\Installer;%PATH%"
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1
set "WORK=%TEMP%\nemo-native-alloc-build"
if not exist "%WORK%" mkdir "%WORK%"
pushd "%WORK%"
cl /nologo /O2 /MT /W4 /WX /GS /Brepro /c "%HERE%nemo_native_alloc.c" /Fo:nemo_native_alloc.obj || (popd & exit /b 1)
link /nologo /DLL /Brepro /OPT:REF /OPT:ICF /out:"%OUT%\nemo_native_alloc.dll" nemo_native_alloc.obj kernel32.lib || (popd & exit /b 1)
del /q nemo_native_alloc.obj "%OUT%\nemo_native_alloc.exp" "%OUT%\nemo_native_alloc.lib" 2>nul
popd
certutil -hashfile "%OUT%\nemo_native_alloc.dll" SHA256 | findstr /v ":"
endlocal
