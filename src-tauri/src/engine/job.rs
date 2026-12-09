// The engine's process tree as one unit.
//
// `vo serve` starts a process per job, and a build starts more (render workers, ffmpeg). Windows does not end a
// process's children with it, so the server and everything it starts live in a job object: ending the job ends
// them all, and the system ends the job when the shell's handle closes, however the shell goes (a crash included).
// Jobs nest since Windows 8, so this works under a terminal or an IDE that has its own.

#[cfg(windows)]
mod imp {
    use std::io;
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;

    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectBasicAccountingInformation, JobObjectExtendedLimitInformation,
        QueryInformationJobObject, SetInformationJobObject, TerminateJobObject, JOBOBJECT_BASIC_ACCOUNTING_INFORMATION,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    pub struct ProcessGroup(HANDLE);

    // a job handle may be used from any thread
    unsafe impl Send for ProcessGroup {}
    unsafe impl Sync for ProcessGroup {}

    impl ProcessGroup {
        pub fn new() -> io::Result<Self> {
            // SAFETY: plain Win32 calls on a handle this struct owns; the struct passed in is zeroed and sized.
            unsafe {
                let handle = CreateJobObjectW(std::ptr::null(), std::ptr::null());
                if handle.is_null() {
                    return Err(io::Error::last_os_error());
                }
                let group = ProcessGroup(handle);
                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
                let size = std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32;
                if SetInformationJobObject(handle, JobObjectExtendedLimitInformation, &info as *const _ as *const _, size) == 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(group)
            }
        }

        /// Put a process (and every process it starts from now on) into the group.
        pub fn add(&self, child: &Child) -> io::Result<()> {
            // SAFETY: both handles are alive for the call.
            if unsafe { AssignProcessToJobObject(self.0, child.as_raw_handle() as HANDLE) } == 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        }

        /// End every process in the group.
        pub fn kill(&self) {
            // SAFETY: the handle is alive.
            unsafe { TerminateJobObject(self.0, 1) };
        }

        /// How many processes are alive in the group.
        pub fn count(&self) -> Option<u32> {
            // SAFETY: the struct is zeroed and sized; the handle is alive.
            unsafe {
                let mut info: JOBOBJECT_BASIC_ACCOUNTING_INFORMATION = std::mem::zeroed();
                let size = std::mem::size_of::<JOBOBJECT_BASIC_ACCOUNTING_INFORMATION>() as u32;
                let ok = QueryInformationJobObject(self.0, JobObjectBasicAccountingInformation, &mut info as *mut _ as *mut _, size, std::ptr::null_mut());
                (ok != 0).then_some(info.ActiveProcesses)
            }
        }
    }

    impl Drop for ProcessGroup {
        fn drop(&mut self) {
            // SAFETY: the handle is ours and closed once. Closing it ends what is left in the job.
            unsafe { CloseHandle(self.0) };
        }
    }
}

#[cfg(not(windows))]
mod imp {
    use std::io;
    use std::process::Child;

    /// Not built yet outside Windows (it would be a process group and killpg): the server's own cancel and its
    /// end at EOF are all there is.
    pub struct ProcessGroup;

    impl ProcessGroup {
        pub fn new() -> io::Result<Self> {
            Ok(ProcessGroup)
        }
        pub fn add(&self, _child: &Child) -> io::Result<()> {
            Ok(())
        }
        pub fn kill(&self) {}
        pub fn count(&self) -> Option<u32> {
            None
        }
    }
}

pub use imp::ProcessGroup;
