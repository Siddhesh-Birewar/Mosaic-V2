fn main() {
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["request_clean_quit"])
    )).expect("native capability generation failed");
}
