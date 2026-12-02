//! Taskbar thumbnail buttons: Previous, Play/Pause and Next under the preview you get when you
//! hover Vinyl's taskbar icon (Windows only; the buttons are the ones Spotify shows).
//!
//! Windows hands out the buttons through the `ITaskbarList3` COM interface, which is called
//! here directly through its vtable (the app has no `windows` crate dependency). Clicks arrive
//! as `WM_COMMAND` messages on the window, so the window is subclassed to see them, and the
//! "taskbar button created" message tells us when the buttons can be added (it is sent again
//! if Explorer restarts). Everything here must run on the window's own thread.

use std::cell::RefCell;
use std::ffi::c_void;
use std::sync::atomic::{AtomicIsize, AtomicU32, Ordering};
use std::sync::Mutex;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Event {
    /// The taskbar button exists (or was recreated): the buttons can be added.
    Ready,
    Prev,
    PlayPause,
    Next,
}

const ID_PREV: u32 = 1;
const ID_PLAY: u32 = 2;
const ID_NEXT: u32 = 3;

const WM_COMMAND: u32 = 0x0111;
const THBN_CLICKED: usize = 0x1800;
const GWLP_WNDPROC: i32 = -4;

#[repr(C)]
struct Guid {
    data1: u32,
    data2: u16,
    data3: u16,
    data4: [u8; 8],
}
const CLSID_TASKBAR_LIST: Guid = Guid { data1: 0x56FD_F344, data2: 0xFD6D, data3: 0x11D0, data4: [0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90] };
const IID_TASKBAR_LIST3: Guid = Guid { data1: 0xEA1A_FB91, data2: 0x9E28, data3: 0x4B86, data4: [0x90, 0xE9, 0x9E, 0x9F, 0x8A, 0x5E, 0xEF, 0xAF] };

#[repr(C)]
struct ThumbButton {
    mask: u32,
    id: u32,
    bitmap: u32,
    icon: isize,
    tip: [u16; 260],
    flags: u32,
}
const THB_ICON: u32 = 0x2;
const THB_TOOLTIP: u32 = 0x4;
const THB_FLAGS: u32 = 0x8;

#[repr(C)]
struct IconInfo {
    is_icon: i32,
    x_hotspot: u32,
    y_hotspot: u32,
    mask: isize,
    color: isize,
}

#[link(name = "user32")]
unsafe extern "system" {
    fn SetWindowLongPtrW(hwnd: isize, index: i32, value: isize) -> isize;
    fn CallWindowProcW(prev: isize, hwnd: isize, msg: u32, wparam: usize, lparam: isize) -> isize;
    fn RegisterWindowMessageW(name: *const u16) -> u32;
    fn CreateIconIndirect(info: *const IconInfo) -> isize;
}
#[link(name = "gdi32")]
unsafe extern "system" {
    fn CreateBitmap(w: i32, h: i32, planes: u32, bits_per_pixel: u32, bits: *const c_void) -> isize;
    fn DeleteObject(obj: isize) -> i32;
}
#[link(name = "ole32")]
unsafe extern "system" {
    fn CoInitializeEx(reserved: *mut c_void, flags: u32) -> i32;
    fn CoCreateInstance(clsid: *const Guid, outer: *mut c_void, context: u32, iid: *const Guid, out: *mut *mut c_void) -> i32;
}

static OLD_PROC: AtomicIsize = AtomicIsize::new(0);
static CREATED_MSG: AtomicU32 = AtomicU32::new(0);
type Handler = Box<dyn Fn(Event) + Send>;
static HANDLER: Mutex<Option<Handler>> = Mutex::new(None);

fn emit(ev: Event) {
    if let Some(h) = HANDLER.lock().unwrap_or_else(|e| e.into_inner()).as_ref() {
        h(ev);
    }
}

unsafe extern "system" fn wndproc(hwnd: isize, msg: u32, wparam: usize, lparam: isize) -> isize {
    let created = CREATED_MSG.load(Ordering::Relaxed);
    if created != 0 && msg == created {
        emit(Event::Ready);
    } else if msg == WM_COMMAND && (wparam >> 16) & 0xFFFF == THBN_CLICKED {
        match (wparam & 0xFFFF) as u32 {
            ID_PREV => emit(Event::Prev),
            ID_PLAY => emit(Event::PlayPause),
            ID_NEXT => emit(Event::Next),
            _ => {}
        }
    }
    unsafe { CallWindowProcW(OLD_PROC.load(Ordering::Relaxed), hwnd, msg, wparam, lparam) }
}

/// Starts listening on `hwnd`. `handler` is called (from the window thread) for every event; it
/// should only pass the event along, not do work.
pub fn init(hwnd: isize, handler: impl Fn(Event) + Send + 'static) {
    *HANDLER.lock().unwrap_or_else(|e| e.into_inner()) = Some(Box::new(handler));
    let name: Vec<u16> = "TaskbarButtonCreated".encode_utf16().chain(Some(0)).collect();
    CREATED_MSG.store(unsafe { RegisterWindowMessageW(name.as_ptr()) }, Ordering::Relaxed);
    let proc_ptr: unsafe extern "system" fn(isize, u32, usize, isize) -> isize = wndproc;
    let old = unsafe { SetWindowLongPtrW(hwnd, GWLP_WNDPROC, proc_ptr as usize as isize) };
    OLD_PROC.store(old, Ordering::Relaxed);
}

// ---------------------------------------------------------------- icons

const SIZE: usize = 32; // drawn at 32 px; Windows scales it down for the actual thumbnail bar

#[derive(Clone, Copy)]
enum Glyph {
    Prev,
    Play,
    Pause,
    Next,
}

fn in_triangle(p: (f32, f32), a: (f32, f32), b: (f32, f32), c: (f32, f32)) -> bool {
    let side = |p1: (f32, f32), p2: (f32, f32), p3: (f32, f32)| (p1.0 - p3.0) * (p2.1 - p3.1) - (p2.0 - p3.0) * (p1.1 - p3.1);
    let (d1, d2, d3) = (side(p, a, b), side(p, b, c), side(p, c, a));
    !((d1 < 0.0 || d2 < 0.0 || d3 < 0.0) && (d1 > 0.0 || d2 > 0.0 || d3 > 0.0))
}

fn inside(g: Glyph, x: f32, y: f32) -> bool {
    let bar = |x0: f32, x1: f32| x >= x0 && x <= x1 && (7.0..=25.0).contains(&y);
    match g {
        Glyph::Play => in_triangle((x, y), (11.0, 6.0), (11.0, 26.0), (26.0, 16.0)),
        Glyph::Pause => bar(9.0, 14.5) || bar(17.5, 23.0),
        Glyph::Prev => bar(7.0, 10.5) || in_triangle((x, y), (25.0, 6.0), (25.0, 26.0), (12.0, 16.0)),
        Glyph::Next => bar(21.5, 25.0) || in_triangle((x, y), (7.0, 6.0), (7.0, 26.0), (20.0, 16.0)),
    }
}

/// The glyph as BGRA pixels: light fill with a soft dark edge, so it reads on a light or dark taskbar.
fn render(g: Glyph) -> Vec<u8> {
    let mut cover = [0f32; SIZE * SIZE];
    for py in 0..SIZE {
        for px in 0..SIZE {
            let mut hit = 0;
            for sy in 0..4 {
                for sx in 0..4 {
                    if inside(g, px as f32 + (sx as f32 + 0.5) / 4.0, py as f32 + (sy as f32 + 0.5) / 4.0) {
                        hit += 1;
                    }
                }
            }
            cover[py * SIZE + px] = hit as f32 / 16.0;
        }
    }
    let mut out = vec![0u8; SIZE * SIZE * 4];
    for py in 0..SIZE {
        for px in 0..SIZE {
            let f = cover[py * SIZE + px];
            let mut near = f;
            for (dx, dy) in [(-1i32, 0i32), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)] {
                let (nx, ny) = (px as i32 + dx, py as i32 + dy);
                if (0..SIZE as i32).contains(&nx) && (0..SIZE as i32).contains(&ny) {
                    near = near.max(cover[ny as usize * SIZE + nx as usize]);
                }
            }
            let alpha = f.max(0.55 * near);
            let (light, dark) = (240.0, 28.0);
            let c = (light * f + dark * (1.0 - f)) as u8;
            let o = (py * SIZE + px) * 4;
            out[o..o + 4].copy_from_slice(&[c, c, c, (alpha * 255.0) as u8]);
        }
    }
    out
}

fn make_icon(g: Glyph) -> isize {
    let pixels = render(g);
    let mask = [0u8; SIZE * SIZE / 8]; // all zero: the colour bitmap's own alpha decides what shows
    unsafe {
        let color = CreateBitmap(SIZE as i32, SIZE as i32, 1, 32, pixels.as_ptr() as *const c_void);
        let mask = CreateBitmap(SIZE as i32, SIZE as i32, 1, 1, mask.as_ptr() as *const c_void);
        let info = IconInfo { is_icon: 1, x_hotspot: 0, y_hotspot: 0, mask, color };
        let icon = CreateIconIndirect(&info);
        DeleteObject(color);
        DeleteObject(mask);
        icon
    }
}

// ---------------------------------------------------------------- the taskbar list

struct Taskbar {
    list: *mut c_void,
    prev: isize,
    play: isize,
    pause: isize,
    next: isize,
}

thread_local! {
    static TASKBAR: RefCell<Option<Taskbar>> = const { RefCell::new(None) };
}

type AddButtons = unsafe extern "system" fn(*mut c_void, isize, u32, *const ThumbButton) -> i32;
type UpdateButtons = AddButtons;
type HrInit = unsafe extern "system" fn(*mut c_void) -> i32;

// vtable slots: IUnknown 0-2, ITaskbarList 3-7, ITaskbarList2 8, ITaskbarList3 9-20
const SLOT_HR_INIT: usize = 3;
const SLOT_ADD_BUTTONS: usize = 15;
const SLOT_UPDATE_BUTTONS: usize = 16;

unsafe fn slot(list: *mut c_void, index: usize) -> usize {
    unsafe { *(*(list as *const *const usize)).add(index) }
}

fn tip(text: &str) -> [u16; 260] {
    let mut t = [0u16; 260];
    for (i, c) in text.encode_utf16().take(259).enumerate() {
        t[i] = c;
    }
    t
}

fn button(id: u32, icon: isize, text: &str) -> ThumbButton {
    ThumbButton { mask: THB_ICON | THB_TOOLTIP | THB_FLAGS, id, bitmap: 0, icon, tip: tip(text), flags: 0 }
}

/// Adds the three buttons (call when `Event::Ready` arrives). `Err` carries the failing step and its HRESULT.
pub fn add_buttons(hwnd: isize, playing: bool) -> Result<(), String> {
    unsafe {
        CoInitializeEx(std::ptr::null_mut(), 2); // already initialised by the webview: S_FALSE, fine
        let mut list: *mut c_void = std::ptr::null_mut();
        let hr = CoCreateInstance(&CLSID_TASKBAR_LIST, std::ptr::null_mut(), 1, &IID_TASKBAR_LIST3, &mut list);
        if hr < 0 || list.is_null() {
            return Err(format!("CoCreateInstance failed (0x{:08X})", hr as u32));
        }
        let hr_init: HrInit = std::mem::transmute(slot(list, SLOT_HR_INIT));
        let hr = hr_init(list);
        if hr < 0 {
            return Err(format!("HrInit failed (0x{:08X})", hr as u32));
        }
        let tb = Taskbar { list, prev: make_icon(Glyph::Prev), play: make_icon(Glyph::Play), pause: make_icon(Glyph::Pause), next: make_icon(Glyph::Next) };
        let buttons = [
            button(ID_PREV, tb.prev, "Previous"),
            if playing { button(ID_PLAY, tb.pause, "Pause") } else { button(ID_PLAY, tb.play, "Play") },
            button(ID_NEXT, tb.next, "Next"),
        ];
        let add: AddButtons = std::mem::transmute(slot(list, SLOT_ADD_BUTTONS));
        let hr = add(list, hwnd, buttons.len() as u32, buttons.as_ptr());
        TASKBAR.with(|t| *t.borrow_mut() = Some(tb));
        if hr < 0 { Err(format!("ThumbBarAddButtons failed (0x{:08X})", hr as u32)) } else { Ok(()) }
    }
}

/// Switches the middle button between Play and Pause.
pub fn set_playing(hwnd: isize, playing: bool) {
    TASKBAR.with(|t| {
        if let Some(tb) = t.borrow().as_ref() {
            let b = if playing { button(ID_PLAY, tb.pause, "Pause") } else { button(ID_PLAY, tb.play, "Play") };
            unsafe {
                let update: UpdateButtons = std::mem::transmute(slot(tb.list, SLOT_UPDATE_BUTTONS));
                update(tb.list, hwnd, 1, &b);
            }
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn art(g: Glyph) -> Vec<String> {
        let px = render(g);
        (0..SIZE)
            .step_by(2)
            .map(|y| (0..SIZE).map(|x| match px[(y * SIZE + x) * 4 + 3] { 0..=40 => ' ', 41..=200 => '.', _ => '#' }).collect())
            .collect()
    }

    #[test]
    fn glyphs_are_drawn_where_expected() {
        let centre = |g: Glyph| render(g)[(16 * SIZE + 16) * 4 + 3];
        assert!(centre(Glyph::Play) > 200, "play has ink at the centre");
        assert!(centre(Glyph::Pause) < 100, "pause has a gap between its bars");
        assert!(centre(Glyph::Prev) > 200);
        assert!(centre(Glyph::Next) > 200);
        // corners stay clear
        for g in [Glyph::Prev, Glyph::Play, Glyph::Pause, Glyph::Next] {
            assert_eq!(render(g)[3], 0);
        }
        for g in [Glyph::Prev, Glyph::Play, Glyph::Pause, Glyph::Next] {
            println!("{}", art(g).join("\n"));
        }
    }

    #[test]
    fn vtable_slots_match_itaskbarlist3() {
        // IUnknown (3) + ITaskbarList (5) + ITaskbarList2 (1) puts ITaskbarList3 at 9;
        // SetProgressValue, SetProgressState, RegisterTab, UnregisterTab, SetTabOrder, SetTabActive come first.
        assert_eq!(9 + 6, SLOT_ADD_BUTTONS);
        assert_eq!(SLOT_ADD_BUTTONS + 1, SLOT_UPDATE_BUTTONS);
    }
}
