# DeskScreen: автозагрузка при входе в Windows и запуск сейчас.
# Удалить автозагрузку: удалить ярлык DeskScreen.lnk в shell:startup
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pyw) { $pyw = Join-Path (Split-Path (Get-Command py.exe).Source) 'pythonw.exe' }
if (-not (Test-Path $pyw)) { $pyw = (& py -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))") }

$startup = [Environment]::GetFolderPath('Startup')
$lnk = Join-Path $startup 'DeskScreen.lnk'
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = '"' + (Join-Path $dir 'deskscreen.py') + '"'
$s.WorkingDirectory = $dir
$s.Description = 'DeskScreen'
$s.Save()
Write-Host "Автозагрузка: $lnk -> $pyw"

# перезапуск из этой папки
Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
    Where-Object { $_.CommandLine -like '*deskscreen.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep -Seconds 1
Start-Process -FilePath $pyw -ArgumentList ('"' + (Join-Path $dir 'deskscreen.py') + '"') -WorkingDirectory $dir -WindowStyle Hidden
Start-Sleep -Seconds 3
$p = Get-CimInstance Win32_Process -Filter "Name like 'pythonw%'" | Where-Object { $_.CommandLine -like '*DeskScreen*' }
if ($p) { Write-Host "DeskScreen запущен, PID $($p.ProcessId)" } else { Write-Host "DeskScreen НЕ запустился" }
