fn main() {
    let out_dir = std::path::PathBuf::from(std::env::var_os("OUT_DIR").expect("OUT_DIR is set by Cargo"));
    let bundle_path = out_dir.join("hoshi-backend-runtime.zip");
    println!("cargo:rerun-if-env-changed=HOSHI_BACKEND_BUNDLE");
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("windows") {
        let bundle = std::env::var_os("HOSHI_BACKEND_BUNDLE")
            .map(std::path::PathBuf::from)
            .filter(|path| path.is_file())
            .expect("HOSHI_BACKEND_BUNDLE must point to the portable Windows Python bundle");
        std::fs::copy(bundle, bundle_path).expect("Failed to embed the Windows Python backend");
    } else {
        std::fs::write(bundle_path, []).expect("Failed to write empty backend bundle placeholder");
    }
    tauri_build::build()
}
