[Setup]
AppName=Oparsen
AppVersion=0.1.0
DefaultDirName={autopf}\Oparsen
DefaultGroupName=Oparsen
OutputBaseFilename=Oparsen-Setup
PrivilegesRequired=lowest
[Files]
Source: "dist\Oparsen\*"; DestDir: "{app}"; Flags: recursesubdirs
[Icons]
Name: "{group}\Oparsen"; Filename: "{app}\Oparsen.exe"
Name: "{autodesktop}\Oparsen"; Filename: "{app}\Oparsen.exe"
