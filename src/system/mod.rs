//! Things that deal with this computer: the helper programs (yt-dlp, ffmpeg), media keys and self-update.

pub mod deps;
pub mod mediakeys;
pub mod open;
#[cfg(all(windows, feature = "desktop"))]
pub mod thumbbar;
pub mod update;
