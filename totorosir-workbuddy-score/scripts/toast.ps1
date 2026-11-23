# WorkBuddy Score - Toast Notification (self-contained, no external deps)
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File toast.ps1 <payload.json>
# Payload (simple):  {"title": "...", "message": "..."}
# Payload (rich):    {"title":"...","message":"...","score":"3700","subtitle":"...","details":["..."],"button":"OK"}
# Rich mode shows large score number + button via WinRT ToastGeneric template.
# Falls back to Windows Forms balloon if WinRT unavailable.
# Chinese text is provided via the JSON payload; this script uses only ASCII-safe code.

param([string]$PayloadPath)

Add-Type -AssemblyName System.Windows.Forms | Out-Null
Add-Type -AssemblyName System.Drawing | Out-Null

function Show-RichToast {
    param([string]$Title, [string]$Subtitle, [string]$Score, [string[]]$Details, [string]$ButtonText)
    $appId = "WorkBuddy.Integration.Score"
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime] | Out-Null

    $escTitle = [System.Security.SecurityElement]::Escape($Title)
    $escSubtitle = [System.Security.SecurityElement]::Escape($Subtitle)
    $scoreLine = ""
    if ($Score) {
        $scoreLine = "      <text hint-style='header'>" + [System.Security.SecurityElement]::Escape($Score) + "</text>`n"
    }
    $detailBlock = ""
    if ($Details) {
        foreach ($d in $Details) {
            $detailBlock += "      <text>" + [System.Security.SecurityElement]::Escape($d) + "</text>`n"
        }
    }
    $escBtn = [System.Security.SecurityElement]::Escape($ButtonText)

    $xml = @"
<toast>
  <visual>
    <binding template="ToastGeneric">
      <text>$escTitle</text>
      <text>$escSubtitle</text>
$scoreLine$detailBlock
    </binding>
  </visual>
  <actions>
    <action content="$escBtn" arguments="dismiss" activationType="background" />
  </actions>
</toast>
"@

    $doc = New-Object Windows.Data.Xml.Dom.XmlDocument
    $doc.LoadXml($xml)
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($doc)
    $toast.ExpirationTime = [DateTimeOffset]::Now.AddSeconds(30)
    $notifier.Show($toast)
}

function Show-SimpleToast {
    param([string]$Title, [string]$Message)
    $appId = "WorkBuddy.Integration.Score"
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom, ContentType = WindowsRuntime] | Out-Null
    $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
        [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
    $texts = $template.GetElementsByTagName("text")
    $texts.Item(0).AppendChild($template.CreateTextNode($Title)) | Out-Null
    $texts.Item(1).AppendChild($template.CreateTextNode($Message)) | Out-Null
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
    $notifier.Show($toast)
}

function Show-Balloon {
    param([string]$Title, [string]$Message)
    $notify = New-Object System.Windows.Forms.NotifyIcon
    $notify.Icon = [System.Drawing.SystemIcons]::Information
    $notify.Visible = $true
    $notify.BalloonTipTitle = $Title
    $notify.BalloonTipText = $Message
    $notify.ShowBalloonTip(5000)
    Start-Sleep -Seconds 5
    $notify.Dispose()
}

try {
    if (-not $PayloadPath -or -not (Test-Path $PayloadPath)) {
        exit 1
    }
    $raw = Get-Content -Path $PayloadPath -Raw -Encoding UTF8
    $obj = $raw | ConvertFrom-Json
    $title = [string]($obj.title)
    if ($title -eq "") { $title = "WorkBuddy Score" }
    $score = [string]($obj.score)
    $subtitle = [string]($obj.subtitle)
    $details = $obj.details
    $button = [string]($obj.button)
    $message = [string]($obj.message)
    if (-not $button) { $button = "OK" }

    # Build fallback text for Forms balloon (WinRT failover)
    if ($score) {
        $parts = @()
        if ($subtitle) { $parts += $subtitle }
        $parts += "Score: $score"
        if ($details) { $parts += $details -join "`n" }
        $message = $parts -join "`n"
    }

    try {
        if ($score) {
            Show-RichToast -Title $title -Subtitle $subtitle -Score $score -Details $details -ButtonText $button
        } else {
            Show-SimpleToast -Title $title -Message $message
        }
        exit 0
    } catch {
        try {
            Show-Balloon -Title $title -Message $message
            exit 0
        } catch {
            exit 2
        }
    }
} catch {
    exit 2
}