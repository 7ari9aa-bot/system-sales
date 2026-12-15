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
pub fn list_printers() -> Vec<PrinterDevice> {
    #[cfg(target_os = "windows")]
    {
        let output = std::process::Command::new("powershell")
            .args([
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Printer | Select-Object -ExpandProperty Name",
            ])
            .output();

        if let Ok(out) = output {
            if out.status.success() {
                let text = String::from_utf8_lossy(&out.stdout);
                return text
                    .lines()
                    .map(|l| l.trim())
                    .filter(|l| !l.is_empty())
                    .map(|name| PrinterDevice {
                        name: name.to_string(),
                        vendor_id: None,
                        product_id: None,
                    })
                    .collect();
            }
        }
    }
    vec![]
}

/// Printing must never report success it did not achieve: a cashier who is
/// told the receipt printed will hand over goods against a sale whose only
/// paper copy does not exist. Every failure path below is an `Err` the UI
/// surfaces; non-Windows builds have no printer path at all yet and say so.
#[tauri::command]
pub fn print_raw(data: Vec<u8>) -> Result<(), String> {
    if data.is_empty() {
        return Err("print_job_empty".to_string());
    }

    #[cfg(target_os = "windows")]
    let result = {
        let temp_dir = std::env::temp_dir();
        let file_path = temp_dir.join("fihrist_print_job.bin");
        std::fs::write(&file_path, &data).map_err(|e| format!("print_spool_write_failed: {e}"))?;
        let cmd = format!("Get-Content -Path '{}' | Out-Printer", file_path.display());
        let output = std::process::Command::new("powershell")
            .args(["-NoProfile", "-Command", &cmd])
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
    };

    #[cfg(not(target_os = "windows"))]
    let result = {
        let _ = data;
        Err("printing_not_supported_on_this_platform".to_string())
    };

    result
}

#[tauri::command]
pub fn open_cash_drawer(printer_name: Option<String>) -> Result<(), String> {
    #[cfg(target_os = "windows")]
    let result = {
        // Standard ESC/POS kick pulse: ESC p m t1 t2
        let kick_pulse: [u8; 5] = [0x1B, 0x70, 0x00, 0x19, 0xFA];
        let temp_dir = std::env::temp_dir();
        let file_path = temp_dir.join("fihrist_cash_drawer.bin");
        std::fs::write(&file_path, kick_pulse)
            .map_err(|e| format!("cash_drawer_spool_write_failed: {e}"))?;
        let cmd = match printer_name {
            Some(name) if !name.is_empty() => {
                format!(
                    "Get-Content -Path '{}' | Out-Printer -Name '{}'",
                    file_path.display(),
                    name.replace('\'', "''")
                )
            }
            _ => format!("Get-Content -Path '{}' | Out-Printer", file_path.display()),
        };
        let output = std::process::Command::new("powershell")
            .args(["-NoProfile", "-Command", &cmd])
            .output();
        let _ = std::fs::remove_file(&file_path);
        match output {
            Ok(out) if out.status.success() => Ok(()),
            Ok(out) => Err(format!(
                "cash_drawer_failed: {}",
                String::from_utf8_lossy(&out.stderr).trim()
            )),
            Err(e) => Err(format!("cash_drawer_failed: {e}")),
        }
    };

    #[cfg(not(target_os = "windows"))]
    let result = {
        let _ = printer_name;
        Err("cash_drawer_not_supported_on_this_platform".to_string())
    };

    result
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

#[tauri::command]
pub fn read_auth_session(app: AppHandle) -> Option<String> {
    use tauri::Manager;
    let path = app.path().app_config_dir().ok()?.join(SESSION_FILE_NAME);
    if path.exists() {
        std::fs::read_to_string(&path).ok()
    } else {
        None
    }
}

#[tauri::command]
pub fn write_auth_session(app: AppHandle, session_json: String) -> Result<(), String> {
    use tauri::Manager;
    let dir = app.path().app_config_dir().map_err(|e| e.to_string())?;
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let path = dir.join(SESSION_FILE_NAME);
    std::fs::write(&path, session_json).map_err(|e| e.to_string())?;
    Ok(())
}

#[tauri::command]
pub fn clear_auth_session(app: AppHandle) -> Result<(), String> {
    use tauri::Manager;
    if let Ok(dir) = app.path().app_config_dir() {
        let path = dir.join(SESSION_FILE_NAME);
        if path.exists() {
            let _ = std::fs::remove_file(path);
        }
    }
    Ok(())
}
