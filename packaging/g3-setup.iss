; Instalador de G3 para Windows (Inno Setup 6.5 o posterior: usa GetSHA256OfFile).
;   ISCC /DAppVersion=0.48.3 packaging\g3-setup.iss
; - Instala por usuario sin pedir administrador (PrivilegesRequired=lowest) en {localappdata}\Programs\G3.
; - El programa va de la carpeta dist\G3 (compilación en modo carpeta); los componentes opcionales
;   se DESCARGAN durante la instalación desde su fuente oficial, con versión y SHA-256 fijados en
;   packaging/extras.json (mantener en sintonía con ese archivo).
; - «Iniciar G3 con Windows» escribe el mismo valor de registro que usa la app (Run\G3), sin duplicar.
; - Al instalar o actualizar cierra G3 de forma ordenada primero; si detecta una instalación antigua
;   de G3G3AI, quita su acceso directo y su entrada de inicio automático.
; - La versión se pasa con /DAppVersion=… (leída de g3g3ai/__init__.py por compilar-windows.ps1).

#define AppName "G3"
#define AppPublisher "G3"
#ifndef AppVersion
#define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F4C2A61-9E3B-4C7D-A1E5-2B6F0C9D8E47}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\G3
AppendDefaultDirName=no
UsePreviousAppDir=yes
PrivilegesRequired=lowest
SetupIconFile=icon.ico
UninstallDisplayName=G3
UninstallDisplayIcon={app}\G3.exe
OutputDir=..\dist
OutputBaseFilename=G3-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
DisableDirPage=no

[Types]
; Explícitos: «Recomendada» marca lo que G3 usa ya; lo opcional (Gemma, voces…) sólo se marca a mano.
Name: "recomendada"; Description: "Recomendada"
Name: "personalizada"; Description: "Personalizada"; Flags: iscustom

[Components]
Name: "gemma"; Description: "Opcional: Gemma 4 E2B, modelo local ligero para probar y tareas básicas (unos 4 GB con su visión; sólo se descarga si lo marcas). Si no, G3 te recomendará modelos según tu equipo."
Name: "extras"; Description: "Programas que usa G3: motor de modelos, dictado, audio y vídeo, navegador…"
Name: "extras/llamacpu"; Description: "Motor llama.cpp (CPU) (~30 MB)"; Types: recomendada
Name: "extras/llamavulkan"; Description: "Motor llama.cpp (Vulkan, GPU AMD/Intel/NVIDIA) (~35 MB)"; Types: recomendada
Name: "extras/whisper"; Description: "whisper.cpp + modelo small: dictado y transcripción local (~260 MB)"; Types: recomendada
Name: "extras/piper"; Description: "Piper + voz en español (licencia MIT, permite redistribuir) (~180 MB) — aún no lo usa G3: para una próxima versión"
Name: "extras/ffmpeg"; Description: "FFmpeg: audio y vídeo (~90 MB)"; Types: recomendada
Name: "extras/node"; Description: "Node.js LTS portátil (~60 MB)"; Types: recomendada
Name: "extras/chromium"; Description: "Chromium de Playwright: navegador para automatizar (~160 MB)"; Types: recomendada
Name: "extras/embeddings"; Description: "Modelo de embeddings (nomic-embed-text, Apache-2.0): búsqueda semántica local (~90 MB) — aún no lo usa G3: para una próxima versión"
Name: "extras/sd"; Description: "stable-diffusion.cpp: imágenes locales (~25 MB)"; Types: recomendada
Name: "extras/python"; Description: "Python portátil (~60 MB)"; Types: recomendada
Name: "extras/git"; Description: "Git portátil (MinGit) (~40 MB)"; Types: recomendada
Name: "extras/tesseract"; Description: "Tesseract OCR + español (opcional) (~75 MB) — aún no lo usa G3: para una próxima versión"
Name: "extras/pandoc"; Description: "Pandoc: conversión de documentos (opcional) (~40 MB) — aún no lo usa G3: para una próxima versión"
Name: "extras/uv"; Description: "uv: paquetes de Python ultrarrápido (opcional) (~35 MB)"; Types: recomendada
Name: "extras/kokoro"; Description: "Kokoro: voz local mejorada (opcional, Apache-2.0) (~400 MB) — aún no lo usa G3: para una próxima versión"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; Flags: unchecked
Name: "autostart"; Description: "Iniciar G3 con Windows (queda minimizado en la bandeja)"; Flags: unchecked

[Files]
; El programa (compilación en modo carpeta dist\G3)
Source: "..\dist\G3\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion createallsubdirs

[Icons]
Name: "{userprograms}\G3"; Filename: "{app}\G3.exe"
Name: "{userdesktop}\G3"; Filename: "{app}\G3.exe"; Tasks: desktopicon

[Registry]
; El mismo mecanismo y valor que usa la app (desktop_extras.py: HKCU\...\Run, valor «G3»).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
    ValueName: "G3"; ValueData: """{app}\G3.exe"" --tray"; Tasks: autostart; Flags: uninsdeletevalue

[InstallDelete]
; Limpieza de la instalación antigua de G3G3AI (mismos datos, otro nombre de programa)
Type: files; Name: "{userprograms}\G3G3AI.lnk"
Type: files; Name: "{userstartmenu}\G3G3AI.lnk"
Type: files; Name: "{userdesktop}\G3G3AI.lnk"

[Run]
Filename: "{app}\G3.exe"; Description: "Abrir G3"; Flags: nowait postinstall runasoriginaluser

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.G3-nueva"
Type: files; Name: "{app}\g3-actualizar.cmd"

[Code]
var
  DPage: TDownloadWizardPage;
  Nombres, Destinos, Sumas: array of String;

procedure Add(const Comp, Url, Nombre, Destino, Suma: String);
begin
  DPage.Add(Url, Nombre, '');
  SetArrayLength(Nombres, GetArrayLength(Nombres) + 1);
  SetArrayLength(Destinos, GetArrayLength(Destinos) + 1);
  SetArrayLength(Sumas, GetArrayLength(Sumas) + 1);
  Nombres[GetArrayLength(Nombres) - 1] := Nombre;
  Destinos[GetArrayLength(Destinos) - 1] := Destino;
  Sumas[GetArrayLength(Sumas) - 1] := Suma;
end;

procedure EncolarComponentes();
begin
  // Versión y SHA-256 fijados en packaging/extras.json (mantener en sintonía)
  if IsComponentSelected('extras/llamacpu') then begin
    Add('extras/llamacpu', 'https://github.com/ggml-org/llama.cpp/releases/download/b13028/llama-b13028-bin-win-cpu-x64.zip', 'llama-cpu.zip', 'G3G3AI-extras\llama-cpu', '');
  end;
  if IsComponentSelected('extras/llamavulkan') then begin
    Add('extras/llamavulkan', 'https://github.com/ggml-org/llama.cpp/releases/download/b13028/llama-b13028-bin-win-vulkan-x64.zip', 'llama-vulkan.zip', 'G3G3AI-extras\llama-vulkan', '');
  end;
  if IsComponentSelected('extras/whisper') then begin
    Add('extras/whisper', 'https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip', 'whisper-bin-x64.zip', 'G3G3AI-extras\whisper', '');
    Add('extras/whisper', 'https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small-q5_1.bin', 'ggml-small-q5_1.bin', 'G3G3AI-extras\whisper', '');
  end;
  if IsComponentSelected('extras/piper') then begin
    Add('extras/piper', 'https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip', 'piper_windows_amd64.zip', 'G3G3AI-extras\piper', '');
    Add('extras/piper', 'https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx?download=true', 'es_ES-davefx-medium.onnx', 'G3G3AI-extras\piper', '');
    Add('extras/piper', 'https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/es/es_ES/davefx/medium/es_ES-davefx-medium.onnx.json?download=true', 'es_ES-davefx-medium.onnx.json', 'G3G3AI-extras\piper', '');
  end;
  if IsComponentSelected('extras/ffmpeg') then begin
    Add('extras/ffmpeg', 'https://github.com/GyanD/codexffmpeg/releases/download/7.1.1/ffmpeg-7.1.1-essentials_build.zip', 'ffmpeg-essentials.zip', 'G3G3AI-extras\ffmpeg', '');
  end;
  if IsComponentSelected('extras/node') then begin
    Add('extras/node', 'https://nodejs.org/dist/v22.14.0/node-v22.14.0-win-x64.zip', 'node.zip', 'G3G3AI-extras\node', '');
  end;
  if IsComponentSelected('extras/chromium') then begin
    Add('extras/chromium', 'https://cdn.playwright.dev/dbazure/download/playwright/builds/chromium/1148/chromium-win64.zip', 'chromium-win64.zip', 'G3G3AI-extras\chromium', '');
  end;
  if IsComponentSelected('extras/embeddings') then begin
    Add('extras/embeddings', 'https://huggingface.co/nomic-ai/nomic-embed-text-v1.5-GGUF/resolve/main/nomic-embed-text-v1.5.Q4_K_M.gguf?download=true', 'nomic-embed-text-v1.5.Q4_K_M.gguf', 'G3G3AI-extras\embeddings', '');
  end;
  if IsComponentSelected('extras/sd') then begin
    Add('extras/sd', 'https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1202-825c96f/sd-master-825c96f-bin-win-vulkan-x64.zip', 'sd.zip', 'G3G3AI-extras\sd', '');
  end;
  if IsComponentSelected('extras/python') then begin
    Add('extras/python', 'https://github.com/astral-sh/python-build-standalone/releases/download/20261201/cpython-3.12.16%2B20261201-x86_64-pc-windows-msvc-install_only.tar.gz', 'python.tar.gz', 'G3G3AI-extras\python', '');
  end;
  if IsComponentSelected('extras/git') then begin
    Add('extras/git', 'https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.2/MinGit-2.56.1.2-64-bit.zip', 'mingit.zip', 'G3G3AI-extras\git', '');
  end;
  if IsComponentSelected('gemma') then begin
    Add('gemma', 'https://huggingface.co/unsloth/gemma-4-E2B-it-GGUF/resolve/main/gemma-4-E2B-it-Q4_K_M.gguf?download=true', 'gemma-4-E2B-it-Q4_K_M.gguf', 'modelos', '740185B21D22CEB83A11C3AA62AD5842EF32C70F6096D756BBEE85A1E4EC34B8');
    Add('gemma', 'https://huggingface.co/unsloth/gemma-4-E2B-it-GGUF/resolve/main/mmproj-F16.gguf?download=true', 'mmproj-F16.gguf', 'modelos', '140BE8D7849741F88C50757D529B84373EE8E27052CC2236855B537F4A8215FA');
  end;
  if IsComponentSelected('extras/tesseract') then begin
    Add('extras/tesseract', 'https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe', 'tesseract-setup.exe', 'G3G3AI-extras\tesseract', '');
    Add('extras/tesseract', 'https://github.com/tesseract-ocr/tessdata_fast/raw/main/spa.traineddata', 'spa.traineddata', 'G3G3AI-extras\tesseract', '');
  end;
  if IsComponentSelected('extras/pandoc') then begin
    Add('extras/pandoc', 'https://github.com/jgm/pandoc/releases/download/3.6.4/pandoc-3.6.4-windows-x86_64.zip', 'pandoc.zip', 'G3G3AI-extras\pandoc', '');
  end;
  if IsComponentSelected('extras/uv') then begin
    Add('extras/uv', 'https://github.com/astral-sh/uv/releases/download/0.6.14/uv-x86_64-pc-windows-msvc.zip', 'uv.zip', 'G3G3AI-extras\uv', '');
  end;
  if IsComponentSelected('extras/kokoro') then begin
    Add('extras/kokoro', 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx', 'kokoro-v1.0.onnx', 'G3G3AI-extras\kokoro', '');
    Add('extras/kokoro', 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin', 'voices-v1.0.bin', 'G3G3AI-extras\kokoro', '');
  end;
end;

procedure InitializeWizard();
begin
  DPage := CreateDownloadPage('Descargando componentes', 'G3 está descargando los componentes elegidos de sus fuentes oficiales…', nil);
end;

function CerrarG3(): Boolean;
var
  R: Integer;
begin
  // Cierra G3 (y el G3G3AI.exe antiguo) de forma ordenada (CloseMainWindow) y, si sigue abierto, termina el
  // árbol entero de procesos: así no queda ningún llama-server con el modelo en memoria ocupando el puerto.
  Exec(ExpandConstant('{sys}\cmd.exe'), '/C powershell -NoProfile -WindowStyle Hidden -Command ' +
    '"Get-Process G3,G3G3AI -ErrorAction SilentlyContinue | ForEach-Object { $null = $_.CloseMainWindow() }; ' +
    'Start-Sleep 4; Get-Process G3,G3G3AI -ErrorAction SilentlyContinue | ForEach-Object { taskkill /F /T /PID $_.Id | Out-Null }"',
    '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := True;
end;

function QuitarRestosAntiguos(): Boolean;
var
  R: Integer;
begin
  // Instalación antigua de G3G3AI: quita su entrada de inicio automático para no dejar dos
  RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'G3G3AI');
  Exec(ExpandConstant('{sys}\cmd.exe'), '/C del /F /Q "%USERPROFILE%\Desktop\G3G3AI.lnk" >nul 2>&1', '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CerrarG3();
  QuitarRestosAntiguos();
  Result := '';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  I: Integer;
  Fallo: String;
begin
  Result := True;
  if (CurPageID = wpReady) and (IsComponentSelected('gemma') or IsComponentSelected('extras/llamacpu') or
      IsComponentSelected('extras/llamavulkan') or IsComponentSelected('extras/whisper') or
      IsComponentSelected('extras/piper') or IsComponentSelected('extras/ffmpeg') or
      IsComponentSelected('extras/node') or IsComponentSelected('extras/chromium') or
      IsComponentSelected('extras/embeddings') or IsComponentSelected('extras/sd') or
      IsComponentSelected('extras/python') or IsComponentSelected('extras/git') or
      IsComponentSelected('extras/tesseract') or IsComponentSelected('extras/pandoc') or
      IsComponentSelected('extras/uv') or IsComponentSelected('extras/kokoro')) then begin
    SetArrayLength(Nombres, 0); SetArrayLength(Destinos, 0); SetArrayLength(Sumas, 0);
    DPage.Clear;
    EncolarComponentes();
    Fallo := '';
    if GetArrayLength(Nombres) > 0 then begin
      DPage.Show;
      try
        try
          DPage.Download;
          // Verificación SHA-256 de lo descargado (sólo los que tienen suma fijada)
          for I := 0 to GetArrayLength(Nombres) - 1 do begin
            if Sumas[I] <> '' then begin
              if Uppercase(GetSHA256OfFile(ExpandConstant('{tmp}\') + Nombres[I])) <> Sumas[I] then
                Fallo := 'La descarga de ' + Nombres[I] + ' no coincide con su huella SHA-256.';
            end;
          end;
          if Fallo <> '' then
            RaiseException(Fallo);
        except
          if SuppressibleMsgBox('Falló la descarga de un componente (' + GetExceptionMessage + ').' + #13#10 + #13#10 +
            '¿Seguir sin él? Podrás descargarlo más tarde desde la propia G3.', mbError, MB_YESNO, IDYES) = IDNO then
            Result := False;
        end;
      finally
        DPage.Hide;
      end;
    end;
  end;
end;

procedure ColocarDescargas();
var
  I, R: Integer;
  Src, Dst, DstDir: String;
begin
  for I := 0 to GetArrayLength(Nombres) - 1 do begin
    Src := ExpandConstant('{tmp}\') + Nombres[I];
    if not FileExists(Src) then
      Continue;
    DstDir := ExpandConstant('{app}\') + Destinos[I];
    if not DirExists(DstDir) then
      ForceDirectories(DstDir);
    if Pos('.zip', Lowercase(Nombres[I])) = Length(Nombres[I]) - 3 then begin
      // Archivo comprimido: extraer en su carpeta destino
      Exec(ExpandConstant('{sys}\cmd.exe'), '/C powershell -NoProfile -WindowStyle Hidden -Command ' +
        '"Expand-Archive -LiteralPath ''' + Src + ''' -DestinationPath ''' + DstDir + ''' -Force"',
        '', SW_HIDE, ewWaitUntilTerminated, R);
      // Extracto temporal fuera
      DeleteFile(Src);
    end else if Pos('.tar.gz', Lowercase(Nombres[I])) > 0 then begin
      Exec(ExpandConstant('{sysnative}\tar.exe'), '-xzf "' + Src + '" -C "' + DstDir + '"', '', SW_HIDE, ewWaitUntilTerminated, R);
      DeleteFile(Src);
    end else begin
      Dst := DstDir + '\' + Nombres[I];
      if FileExists(Dst) then
        DeleteFile(Dst);
      FileCopy(Src, Dst, False);
      // Nota de licencia junto al programa
      SaveStringToFile(ExpandConstant('{app}\licencias\LEEME-descargas.txt'),
        Nombres[I] + ' — descargado de su fuente oficial; licencia y suma SHA-256 en packaging/extras.json' + #13#10, True);
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    if GetArrayLength(Nombres) > 0 then begin
      ForceDirectories(ExpandConstant('{app}\licencias'));
      ColocarDescargas();
    end;
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  CerrarG3();   // G3 suele seguir en la bandeja: cerrarlo antes de borrar nada
  // Por defecto SÍ se conservan las conversaciones y los ajustes (viven fuera de la carpeta del programa)
  if SuppressibleMsgBox('¿Quieres conservar tus conversaciones y ajustes de G3?' + #13#10 +
            '(Sí = conservar. Los datos viven fuera de la carpeta del programa y no se tocan al desinstalar.)',
            mbConfirmation, MB_YESNO, IDYES) = IDNO then begin   // sin nadie delante: conservar
    DelTree(ExpandConstant('{userappdata}\G3G3AI'), True, True, True);
    DelTree(ExpandConstant('{localappdata}\G3G3AI'), True, True, True);
  end;
end;
