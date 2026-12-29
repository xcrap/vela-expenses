use std::{
    env,
    ffi::{c_char, c_int, c_void, CStr, CString},
    fs,
    process::ExitCode,
    ptr,
};

include!("queries.rs"); // generated from queries.vel

type Handle = *mut c_void;
#[link(name = "sqlite3")]
extern "C" {
    fn sqlite3_open(path: *const c_char, db: *mut Handle) -> c_int;
    fn sqlite3_prepare_v2(
        db: Handle,
        sql: *const c_char,
        len: c_int,
        stmt: *mut Handle,
        tail: *mut *const c_char,
    ) -> c_int;
    fn sqlite3_bind_text(
        stmt: Handle,
        n: c_int,
        data: *const c_char,
        len: c_int,
        destroy: Option<unsafe extern "C" fn(Handle)>,
    ) -> c_int;
    fn sqlite3_step(stmt: Handle) -> c_int;
    fn sqlite3_column_int64(stmt: Handle, column: c_int) -> i64;
    fn sqlite3_finalize(stmt: Handle) -> c_int;
    fn sqlite3_close(db: Handle) -> c_int;
}

struct Database(Handle);
impl Drop for Database {
    fn drop(&mut self) {
        unsafe {
            sqlite3_close(self.0);
        }
    }
}

struct Statement(Handle);
impl Drop for Statement {
    fn drop(&mut self) {
        unsafe {
            sqlite3_finalize(self.0);
        }
    }
}

fn run() -> Result<(), &'static str> {
    let args: Vec<_> = env::args().collect();
    if args.len() != 4 || args[1] != "import" {
        return Err("usage: expenses import DATABASE FILE.json");
    }
    let path = CString::new(&*args[2]).map_err(|_| "invalid path")?;
    let data = fs::read_to_string(&args[3]).map_err(|_| "cannot read file")?;
    let _: serde::de::IgnoredAny = serde_json::from_str(&data).map_err(|_| "invalid JSON")?;
    let len = c_int::try_from(data.len()).map_err(|_| "file too large")?;
    let mut db = Database(ptr::null_mut());
    // Each statement is finalized before closing the database or dropping the bound data.
    let [entries, categories, total, largest] = unsafe {
        if sqlite3_open(path.as_ptr(), &mut db.0) != 0 {
            return Err("open failed");
        }
        let prepare = |query: &CStr| {
            let mut s = Statement(ptr::null_mut());
            if sqlite3_prepare_v2(db.0, query.as_ptr(), -1, &mut s.0, ptr::null_mut()) != 0 {
                return Err("prepare failed");
            }
            Ok(s)
        };
        let binary = prepare(PROBE).is_ok_and(|stmt| sqlite3_step(stmt.0) == 100);
        if sqlite3_step(prepare(SCHEMA)?.0) != 101 {
            return Err("schema failed");
        }
        let insert = prepare(if binary { UPSERT_BINARY } else { UPSERT })?;
        if sqlite3_bind_text(insert.0, 1, data.as_ptr().cast(), len, None) != 0
            || sqlite3_step(insert.0) != 101
        {
            return Err("import failed");
        }
        let stmt = prepare(TOTALS)?;
        if sqlite3_step(stmt.0) != 100 {
            return Err("summary failed");
        }
        let values = [0, 1, 2, 3].map(|i| sqlite3_column_int64(stmt.0, i));
        if sqlite3_step(stmt.0) != 101 {
            return Err("summary failed");
        }
        values
    };
    println!("[{{\"entries\":{entries},\"categories\":{categories},\"total_cents\":{total},\"largest_cents\":{largest}}}]");
    Ok(())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(message) => {
            eprintln!("{message}");
            ExitCode::FAILURE
        }
    }
}
