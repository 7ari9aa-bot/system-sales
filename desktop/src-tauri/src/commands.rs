use serde::Deserialize;
use serde::Serialize;
use tauri::AppHandle;

use crate::redaction;

/// Whatever the platform can say about the machine it is running on.
///
/// Every field comes from the resolved Tauri config (`tauri.conf.json`), not
/// from Cargo: the Cargo package name is `fihrist-desktop`, which is not the
/// brand, and the config is also where `identifier` lives. The TypeScript
/// side validates this shape with zod and requires `identifier` — omitting it
/// (as this struct once did) made every `app_info` call fail validation, so
/// Settings silently fell back to an invented version and OS.
#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AppInfo {
    product_name: String,
    version: String,
    identifier: String,
    os: &'static str,
}

const OS: &str = if cfg!(target_os = "windows") {
    "windows"
} else if cfg!(target_os = "macos") {
    "macos"
} else if cfg!(target_os = "linux") {
    "linux"
} else {
    "unknown"
};

#[tauri::command]
pub fn app_info(app: AppHandle) -> AppInfo {
    let config = app.config();
    let package = app.package_info();

    AppInfo {
        product_name: config
            .product_name
            .clone()
            .unwrap_or_else(|| package.name.clone()),
        version: config
            .version
            .clone()
            .unwrap_or_else(|| package.version.to_string()),
        identifier: config.identifier.clone(),
        os: OS,
    }
}

/// A record the UI already redacted once. The logger filters again on the way
/// out: two independent chances for a token not to reach a file.
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct LogRecordIn {
    level: String,
    message: String,
    fields: serde_json::Value,
    request_id: Option<String>,
    sink: String,
}

#[tauri::command]
pub fn log_write(record: LogRecordIn) {
    let level = match record.level.as_str() {
        "debug" => log::Level::Debug,
        "warn" => log::Level::Warn,
        "error" => log::Level::Error,
        _ => log::Level::Info,
    };
    let line = redaction::render(
        &record.message,
        &record.fields,
        record.request_id.as_deref(),
    );

    log::log!(target: record.sink.as_str(), level, "{line}");
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PrinterDevice {
    pub name: String,
    pub vendor_id: Option<u16>,
    pub product_id: Option<u16>,
}

#[tauri::command]
pub fn list_printers() -> Result<Vec<PrinterDevice>, String> {
    #[cfg(target_os = "windows")]
    let result = {
        let output = std::process::Command::new("powershell")
            .args([
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Printer | Select-Object -ExpandProperty Name",
            ])
            .output()
            .map_err(|e| format!("printer_list_failed: {e}"))?;
        if !output.status.success() {
            return Err(format!(
                "printer_list_failed: {}",
                String::from_utf8_lossy(&output.stderr).trim()
            ));
        }
        let text = String::from_utf8_lossy(&output.stdout);
        Ok(text
            .lines()
            .map(|l| l.trim())
            .filter(|l| !l.is_empty())
            .map(|name| PrinterDevice {
                name: name.to_string(),
                vendor_id: None,
                product_id: None,
            })
            .collect())
    };

    #[cfg(not(target_os = "windows"))]
    let result = Err("printing_not_supported_on_this_platform".to_string());

    result
}

/// Send ESC/POS bytes to a Windows printer as a RAW spool job.
///
/// The previous path piped the job through `Get-Content | Out-Printer`,
/// which decodes the bytes as text and re-encodes them for the driver:
/// control bytes (ESC @, GS V cut, the drawer pulse) were mangled or
/// dropped, so a "successful" print could be a blank or garbled receipt.
/// RAW via winspool.drv hands the printer the exact bytes. The P/Invoke
/// helper is compiled by PowerShell's Add-Type at call time; every failure
/// (no such printer, spooler refusal, short write) is an `Err` carrying the
/// Win32 error, never a silent Ok.
#[cfg(target_os = "windows")]
fn print_raw_windows(data: &[u8], printer_name: Option<&str>) -> Result<(), String> {
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    let file_path = std::env::temp_dir().join(format!("fihrist_print_{stamp}.bin"));
    std::fs::write(&file_path, data).map_err(|e| format!("print_spool_write_failed: {e}"))?;

    let printer_expr = match printer_name {
        Some(name) if !name.is_empty() => format!("'{}'", name.replace('\'', "''")),
        _ => "(Get-CimInstance Win32_Printer -Filter 'Default=True').Name".to_string(),
    };
    let script = format!(
        r#"
$ErrorActionPreference = 'Stop'
Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Runtime.InteropServices;
public static class FihristRawPrinter {{
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    public class DOCINFO {{ public string pDocName; public string pOutputFile; public string pDataType; }}
    [DllImport("winspool.drv", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern bool OpenPrinter(string name, out IntPtr handle, IntPtr defaults);
    [DllImport("winspool.drv", SetLastError = true)]
    public static extern bool ClosePrinter(IntPtr handle);
    [DllImport("winspool.drv", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern int StartDocPrinter(IntPtr handle, int level, DOCINFO doc);
    [DllImport("winspool.drv", SetLastError = true)]
    public static extern bool EndDocPrinter(IntPtr handle);
    [DllImport("winspool.drv", SetLastError = true)]
    public static extern bool StartPagePrinter(IntPtr handle);
    [DllImport("winspool.drv", SetLastError = true)]
    public static extern bool EndPagePrinter(IntPtr handle);
    [DllImport("winspool.drv", SetLastError = true)]
    public static extern bool WritePrinter(IntPtr handle, byte[] bytes, int count, out int written);
    public static void Send(string printer, string path) {{
        byte[] bytes = File.ReadAllBytes(path);
        IntPtr handle;
        if (!OpenPrinter(printer, out handle, IntPtr.Zero))
            throw new Exception("OpenPrinter failed, Win32 " + Marshal.GetLastWin32Error());
        try {{
            var doc = new DOCINFO {{ pDocName = "FIHRIST", pDataType = "RAW" }};
            if (StartDocPrinter(handle, 1, doc) == 0)
                throw new Exception("StartDocPrinter failed, Win32 " + Marshal.GetLastWin32Error());
            try {{
                if (!StartPagePrinter(handle))
                    throw new Exception("StartPagePrinter failed, Win32 " + Marshal.GetLastWin32Error());
                int written;
                if (!WritePrinter(handle, bytes, bytes.Length, out written) || written != bytes.Length)
                    throw new Exception("WritePrinter wrote " + written + " of " + bytes.Length + ", Win32 " + Marshal.GetLastWin32Error());
                EndPagePrinter(handle);
            }} finally {{ EndDocPrinter(handle); }}
        }} finally {{ ClosePrinter(handle); }}
    }}
}}
'@
$printer = {printer_expr}
if (-not $printer) {{ throw 'no_default_printer_configured' }}
[FihristRawPrinter]::Send($printer, '{path}')
"#,
        path = file_path.display().to_string().replace('\'', "''")
    );
    let output = std::process::Command::new("powershell")
        .args(["-NoProfile", "-NonInteractive", "-Command", &script])
        .output();
    let _ = std::fs::remove_file(&file_path);
    match output {
        Ok(out) if out.status.success() => Ok(()),
        Ok(out) => Err(format!(
            "print_failed: {}",
            String::from_utf8_lossy(&out.stderr).trim()
        )),
        Err(e) => Err(format!("print_failed: {e}")),
    }
}

/// Printing must never report success it did not achieve: a cashier who is
/// told the receipt printed will hand over goods against a sale whose only
/// paper copy does not exist. Every failure path below is an `Err` the UI
/// surfaces; non-Windows builds have no printer path at all yet and say so.
#[tauri::command]
pub fn print_raw(data: Vec<u8>, printer_name: Option<String>) -> Result<(), String> {
    if data.is_empty() {
        return Err("print_job_empty".to_string());
    }

    #[cfg(target_os = "windows")]
    let result = print_raw_windows(&data, printer_name.as_deref());

    #[cfg(not(target_os = "windows"))]
    let result = {
        let _ = (data, printer_name);
        Err("printing_not_supported_on_this_platform".to_string())
    };

    result
}

#[tauri::command]
pub fn open_cash_drawer(printer_name: Option<String>) -> Result<(), String> {
    // Standard ESC/POS kick pulse: ESC p m t1 t2 (drawer pin 2, 50ms/500ms).
    // It rides the same RAW path as receipts; a drawer that did not open is
    // an Err, not a resolved promise.
    #[cfg(target_os = "windows")]
    let result = print_raw_windows(&[0x1B, 0x70, 0x00, 0x19, 0xFA], printer_name.as_deref())
        .map_err(|e| e.replacen("print_failed", "cash_drawer_failed", 1));

    #[cfg(not(target_os = "windows"))]
    let result = {
        let _ = printer_name;
        Err("cash_drawer_not_supported_on_this_platform".to_string())
    };

    result
}

/// Durable local documents: the offline outbox, held carts, and
/// workstation preferences (last tab, chosen printer). The name is an
/// allowlist, never a path: the webview can ask for these three and
/// nothing else. Writes are atomic (temp file + rename + fsync) so a
/// power cut mid-write leaves either the old document or the new one,
/// never a torn half-sale.
const LOCAL_DOCUMENTS: &[&str] = &["outbox.json", "held-carts.json", "workstation.json"];

fn local_document_path(app: &AppHandle, name: &str) -> Result<std::path::PathBuf, String> {
    use tauri::Manager;
    if !LOCAL_DOCUMENTS.contains(&name) {
        return Err(format!("local_document_not_allowed: {name}"));
    }
    let dir = app
        .path()
        .app_config_dir()
        .map_err(|e| format!("local_document_dir_failed: {e}"))?;
    std::fs::create_dir_all(&dir).map_err(|e| format!("local_document_dir_failed: {e}"))?;
    Ok(dir.join(name))
}

#[tauri::command]
pub fn read_local_document(app: AppHandle, name: String) -> Result<Option<String>, String> {
    let path = local_document_path(&app, &name)?;
    match std::fs::read_to_string(&path) {
        Ok(text) => Ok(Some(text)),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(None),
        Err(e) => Err(format!("local_document_read_failed: {e}")),
    }
}

#[tauri::command]
pub fn write_local_document(app: AppHandle, name: String, value: String) -> Result<(), String> {
    use std::io::Write;
    let path = local_document_path(&app, &name)?;
    let tmp = path.with_extension("json.tmp");
    {
        let mut file =
            std::fs::File::create(&tmp).map_err(|e| format!("local_document_write_failed: {e}"))?;
        file.write_all(value.as_bytes())
            .map_err(|e| format!("local_document_write_failed: {e}"))?;
        file.sync_all()
            .map_err(|e| format!("local_document_write_failed: {e}"))?;
    }
    std::fs::rename(&tmp, &path).map_err(|e| format!("local_document_write_failed: {e}"))
}

/// There is no updater in this build: no plugin, no endpoint, no signing
/// key. The previous stub always answered "no update", which Settings
/// rendered as "you are on the latest approved version" — a claim nobody
/// had checked — and `install_update` reported success while doing nothing.
/// Until a real signed updater lands, both commands say exactly that.
#[tauri::command]
pub fn check_update() -> Result<(), String> {
    Err("updater_not_configured".to_string())
}

#[tauri::command]
pub fn install_update() -> Result<(), String> {
    Err("updater_not_configured".to_string())
}

#[tauri::command]
pub fn open_customer_display(app: AppHandle) -> Result<(), String> {
    use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};
    if let Some(window) = app.get_webview_window("customer_display") {
        let _ = window.show();
        let _ = window.set_focus();
        return Ok(());
    }

    WebviewWindowBuilder::new(
        &app,
        "customer_display",
        WebviewUrl::App("index.html#customer-display".into()),
    )
    .title("Fihrist - شاشة العميل")
    .inner_size(1024.0, 768.0)
    .min_inner_size(640.0, 480.0)
    .resizable(true)
    .build()
    .map_err(|e| e.to_string())?;

    Ok(())
}

#[tauri::command]
pub fn read_settings(app: AppHandle) -> Option<String> {
    use tauri::Manager;
    let path = app
        .path()
        .app_config_dir()
        .ok()?
        .join(crate::shell_url::SETTINGS_FILE_NAME);
    crate::shell_url::read_settings_web_app_url(&path)
}

#[tauri::command]
pub fn write_settings(app: AppHandle, web_app_url: String) -> Result<String, String> {
    use tauri::Manager;
    let validated =
        crate::shell_url::validate_web_app_url(&web_app_url).map_err(|e| format!("{e:?}"))?;

    let dir = app.path().app_config_dir().map_err(|e| e.to_string())?;
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let path = dir.join(crate::shell_url::SETTINGS_FILE_NAME);

    let obj = serde_json::json!({
        "web_app_url": validated
    });
    std::fs::write(&path, obj.to_string()).map_err(|e| e.to_string())?;
    Ok(validated)
}

pub const SESSION_FILE_NAME: &str = "fihrist-session.json";

/// The session (access + refresh tokens) lives in the operating system's
/// credential store — Windows Credential Manager, macOS Keychain, Linux
/// Secret Service — via the `keyring` crate. It used to sit as plaintext
/// JSON in the config directory, readable by any process running as the
/// cashier. The plaintext file is now only a migration source: the first
/// read that finds it moves it into the credential store and deletes it.
///
/// If the credential store is unavailable (a Linux box with no secret
/// service, say), writes fail loudly instead of falling back to
/// plaintext: a session that cannot be stored safely must not be stored
/// unsafely in silence. The UI then simply asks for login again.
const SESSION_KEYRING_SERVICE: &str = "com.fihrist.desktop";
const SESSION_KEYRING_USER: &str = "auth-session";

fn session_entry() -> Result<keyring::Entry, String> {
    keyring::Entry::new(SESSION_KEYRING_SERVICE, SESSION_KEYRING_USER)
        .map_err(|e| format!("session_store_unavailable: {e}"))
}

fn legacy_session_path(app: &AppHandle) -> Option<std::path::PathBuf> {
    use tauri::Manager;
    app.path()
        .app_config_dir()
        .ok()
        .map(|dir| dir.join(SESSION_FILE_NAME))
}

#[tauri::command]
pub fn read_auth_session(app: AppHandle) -> Option<String> {
    if let Ok(entry) = session_entry() {
        match entry.get_password() {
            Ok(session_json) => return Some(session_json),
            Err(keyring::Error::NoEntry) => {}
            Err(_) => return None,
        }
    }
    // Migration: a plaintext session from an older build moves into the
    // credential store and the file is deleted. If the store cannot take
    // it, the session is still returned for this run but the file stays —
    // deleting the only copy would log the shop out for a storage fault.
    let path = legacy_session_path(&app)?;
    let session_json = std::fs::read_to_string(&path).ok()?;
    if let Ok(entry) = session_entry() {
        if entry.set_password(&session_json).is_ok() {
            let _ = std::fs::remove_file(&path);
        }
    }
    Some(session_json)
}

#[tauri::command]
pub fn write_auth_session(app: AppHandle, session_json: String) -> Result<(), String> {
    session_entry()?
        .set_password(&session_json)
        .map_err(|e| format!("session_store_write_failed: {e}"))?;
    // A migrated or stale plaintext copy must not outlive the real store.
    if let Some(path) = legacy_session_path(&app) {
        let _ = std::fs::remove_file(path);
    }
    Ok(())
}

#[tauri::command]
pub fn clear_auth_session(app: AppHandle) -> Result<(), String> {
    if let Ok(entry) = session_entry() {
        match entry.delete_credential() {
            Ok(()) | Err(keyring::Error::NoEntry) => {}
            Err(e) => return Err(format!("session_store_clear_failed: {e}")),
        }
    }
    if let Some(path) = legacy_session_path(&app) {
        let _ = std::fs::remove_file(path);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::LOCAL_DOCUMENTS;

    #[test]
    fn local_documents_allowlist_is_exactly_the_three_documents() {
        assert_eq!(
            LOCAL_DOCUMENTS,
            &["outbox.json", "held-carts.json", "workstation.json"]
        );
        assert!(!LOCAL_DOCUMENTS.contains(&"fihrist-session.json"));
        assert!(!LOCAL_DOCUMENTS.contains(&"../settings.json"));
    }
}
