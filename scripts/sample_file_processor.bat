@echo off
rem ==========================================
rem    Batch Script File Trigger Processor
rem ==========================================
echo ==========================================
echo    File Trigger Event in Batch (.bat)
echo ==========================================
echo Timestamp      : %DATE% %TIME%
echo Triggered File : %1
echo Env File Path  : %TRIGGER_FILE_PATH%
echo Env File Name  : %TRIGGER_FILE_NAME%
echo ------------------------------------------

if exist "%~1" (
    echo Processing file: %~nx1
    echo Full Path: %~f1
    echo File Size: %~z1 bytes
    echo.
    echo Content Preview:
    type "%~1"
) else (
    echo Note: No direct file parameter or file was already archived.
)

echo.
echo ------------------------------------------
echo Batch file processing completed successfully.
echo ==========================================
exit /b 0
