// Diagnostic only: native Windows SDK, one test-owned mouse movement.
// No product authority, no key hook, no clicks, no generic input executor,
// no external windows, no raw markers, coordinates, or event payload logs.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <thread>

static_assert(sizeof(void*) == 8, "Probe requires the hosted x64 SDK target");
static_assert(sizeof(ULONG_PTR) == 8 && sizeof(DWORD) == 4 && sizeof(LONG) == 4);
static_assert(sizeof(INPUT) == 40 && offsetof(INPUT, mi) == 8);
static_assert(sizeof(MOUSEINPUT) == 32 && offsetof(MOUSEINPUT, dwExtraInfo) == 24);
static_assert(sizeof(MSLLHOOKSTRUCT) == 32 && offsetof(MSLLHOOKSTRUCT, flags) == 12
    && offsetof(MSLLHOOKSTRUCT, dwExtraInfo) == 24);
static_assert(sizeof(KEYBDINPUT) == 24 && offsetof(KEYBDINPUT, dwExtraInfo) == 16);
static_assert(sizeof(KBDLLHOOKSTRUCT) == 24 && offsetof(KBDLLHOOKSTRUCT, flags) == 8
    && offsetof(KBDLLHOOKSTRUCT, dwExtraInfo) == 16);

namespace {
struct Counts {
    unsigned seen=0, injected=0, lower=0, exact=0, low32=0, sign64=0, zero=0, other=0;
};
Counts hook_counts, message_counts; // Main thread only, no raw data retained.
std::atomic<bool> observing{false}, unexpected{false}, dispatched{false}, done{false};
std::atomic<UINT> inserted{0};
ULONG_PTR expected=0; // Fixed synthetic test marker, never logged.
POINT target{};
HWND owned=nullptr;

bool same_point(POINT a, POINT b) noexcept { return a.x==b.x && a.y==b.y; }

void classify(Counts &counts, ULONG_PTR actual) noexcept {
    ++counts.seen;
    const ULONG_PTR low=expected & 0xFFFFFFFFULL;
    const ULONG_PTR sign=(low & 0x80000000ULL) ? (0xFFFFFFFF00000000ULL|low) : low;
    if(actual==expected) ++counts.exact;
    else if(actual==0) ++counts.zero;
    else if(expected!=low && actual==low) ++counts.low32;
    else if(sign!=low && sign!=expected && actual==sign) ++counts.sign64;
    else ++counts.other;
}

LRESULT CALLBACK mouse_hook(int code, WPARAM wp, LPARAM lp) {
    if(code==HC_ACTION) {
        if(!observing.load() || lp==0) unexpected.store(true);
        else {
            const auto* info=reinterpret_cast<const MSLLHOOKSTRUCT*>(lp);
            // Read flags and extra attribution only. Never read pt/mouseData/time.
            classify(hook_counts,info->dwExtraInfo);
            if(info->flags & LLMHF_INJECTED) ++hook_counts.injected;
            else unexpected.store(true);
            if(info->flags & LLMHF_LOWER_IL_INJECTED) {
                ++hook_counts.lower;
                unexpected.store(true);
            }
            if(hook_counts.seen>1) unexpected.store(true);
        }
    }
    return CallNextHookEx(nullptr,code,wp,lp);
}

LRESULT CALLBACK wndproc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    if(msg==WM_CLOSE) {
        unexpected.store(true);
        return 0;
    }
    // GetMessageExtraInfo concerns only a message delivered to this owned
    // native window. Compare local test marker domains, never print values.
    if(msg==WM_MOUSEMOVE && observing.load() && hwnd==owned) {
        POINT current{};
        if(GetCursorPos(&current) && same_point(current,target))
            classify(message_counts,static_cast<ULONG_PTR>(GetMessageExtraInfo()));
    }
    return DefWindowProcW(hwnd,msg,wp,lp);
}

void pump() {
    MSG msg{};
    while(PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) {
        if(msg.message==WM_QUIT) { unexpected.store(true); continue; }
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
}

bool safe_scope(POINT point, bool must_differ) {
    DWORD pid=0;
    const DWORD tid=GetWindowThreadProcessId(owned,&pid);
    GUITHREADINFO info{};
    info.cbSize=sizeof(info);
    POINT current{};
    HWND hit=WindowFromPoint(point);
    if(!owned || !IsWindow(owned) || !IsWindowVisible(owned) ||
       pid!=GetCurrentProcessId() || GetForegroundWindow()!=owned ||
       !tid || !GetGUIThreadInfo(tid,&info) || info.hwndActive!=owned ||
       info.hwndFocus!=owned || info.hwndCapture || info.hwndMenuOwner ||
       info.hwndMoveSize || !hit || GetAncestor(hit,GA_ROOT)!=owned ||
       !GetCursorPos(&current) || (must_differ && same_point(current,point))) return false;
    constexpr int modifiers[]={VK_LBUTTON,VK_RBUTTON,VK_MBUTTON,VK_SHIFT,
                                VK_CONTROL,VK_MENU,VK_LWIN,VK_RWIN};
    for(int key:modifiers) if(GetAsyncKeyState(key)&0x8000) return false;
    return !unexpected.load();
}

bool desktop_normalize(POINT point, LONG &dx, LONG &dy) {
    const int left=GetSystemMetrics(SM_XVIRTUALSCREEN),top=GetSystemMetrics(SM_YVIRTUALSCREEN);
    const int width=GetSystemMetrics(SM_CXVIRTUALSCREEN),height=GetSystemMetrics(SM_CYVIRTUALSCREEN);
    if(width<=0 || height<=0 || width>65536 || height>65536 ||
       point.x<left || point.x>=static_cast<std::int64_t>(left)+width ||
       point.y<top || point.y>=static_cast<std::int64_t>(top)+height) return false;
    dx=static_cast<LONG>((2LL*(point.x-left)+1)*65536/(2LL*width));
    dy=static_cast<LONG>((2LL*(point.y-top)+1)*65536/(2LL*height));
    return true;
}

void dispatch_one() {
    LONG dx=0,dy=0;
    if(!safe_scope(target,true) || !desktop_normalize(target,dx,dy)) {
        unexpected.store(true); done.store(true); return;
    }
    INPUT input{};
    input.type=INPUT_MOUSE;
    input.mi.dx=dx; input.mi.dy=dy;
    input.mi.dwFlags=MOUSEEVENTF_MOVE|MOUSEEVENTF_ABSOLUTE|MOUSEEVENTF_VIRTUALDESK;
    input.mi.dwExtraInfo=expected;
    if(!safe_scope(target,true) || input.mi.dwExtraInfo!=expected) {
        unexpected.store(true); done.store(true); return;
    }
    observing.store(true);
    dispatched.store(true);
    inserted.store(SendInput(1,&input,sizeof(input)));
    done.store(true);
}

void print_counts(const char* channel, const Counts& c) {
    std::printf("%s_seen=%u %s_injected=%u %s_lower=%u %s_exact=%u %s_low32=%u "
                "%s_sign_extended=%u %s_zero=%u %s_other=%u\n",
        channel,c.seen,channel,c.injected,channel,c.lower,channel,c.exact,
        channel,c.low32,channel,c.sign64,channel,c.zero,channel,c.other);
}
}

int main(int argc,char** argv) {
    if(argc!=2 || (std::strcmp(argv[1],"wide")!=0 && std::strcmp(argv[1],"narrow")!=0)) {
        std::puts("probe_invalid_mode"); return 1;
    }
    const bool wide=std::strcmp(argv[1],"wide")==0;
    // Separate fresh process per mode, one test-only marker and one movement.
    // Wide low dword has sign bit set to distinguish zero/sign extension.
    expected=wide ? 0x12345678A5C7D1FEULL : 0x05C7D1FEULL;
    std::printf("probe_mode=%s pointer_bits=%zu input_size=%zu input_union_offset=%zu "
                "mouse_size=%zu mouse_extra_offset=%zu mouse_hook_size=%zu "
                "mouse_hook_extra_offset=%zu keyboard_size=%zu keyboard_extra_offset=%zu "
                "keyboard_hook_size=%zu keyboard_hook_extra_offset=%zu\n",
        wide?"wide":"narrow",sizeof(void*)*8,sizeof(INPUT),offsetof(INPUT,mi),
        sizeof(MOUSEINPUT),offsetof(MOUSEINPUT,dwExtraInfo),sizeof(MSLLHOOKSTRUCT),
        offsetof(MSLLHOOKSTRUCT,dwExtraInfo),sizeof(KEYBDINPUT),offsetof(KEYBDINPUT,dwExtraInfo),
        sizeof(KBDLLHOOKSTRUCT),offsetof(KBDLLHOOKSTRUCT,dwExtraInfo));
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    if(GetAwarenessFromDpiAwarenessContext(GetThreadDpiAwarenessContext())!=DPI_AWARENESS_PER_MONITOR_AWARE) {
        std::puts("probe_dpi_unavailable"); return 1;
    }
    const HINSTANCE instance=GetModuleHandleW(nullptr);
    const wchar_t* cls=L"AeroOwnedSdkAttributionProbe";
    WNDCLASSW wc{};
    wc.lpfnWndProc=wndproc; wc.hInstance=instance; wc.lpszClassName=cls;
    wc.hbrBackground=reinterpret_cast<HBRUSH>(COLOR_WINDOW+1);
    if(!RegisterClassW(&wc)) { std::puts("probe_register_failed"); return 1; }
    owned=CreateWindowExW(0,cls,L"Aero owned SDK marker probe",WS_OVERLAPPEDWINDOW,
                           80,80,340,240,nullptr,nullptr,instance,nullptr);
    if(!owned) { std::puts("probe_window_failed"); UnregisterClassW(cls,instance); return 1; }
    ShowWindow(owned,SW_SHOW);
    SetForegroundWindow(owned); SetFocus(owned); UpdateWindow(owned);
    // Drain normal fixture setup messages before listener registration.
    const ULONGLONG settle_until=GetTickCount64()+100;
    while(GetTickCount64()<settle_until) { pump(); Sleep(5); }
    RECT rect{};
    POINT initial{};
    bool chosen=false;
    if(GetClientRect(owned,&rect) && GetCursorPos(&initial)) {
        POINT points[]={{rect.right/3,rect.bottom/3},{2*rect.right/3,2*rect.bottom/3}};
        for(auto point:points) if(ClientToScreen(owned,&point) && !same_point(point,initial)
                                  && safe_scope(point,true)) { target=point; chosen=true; break; }
    }
    if(!chosen) {
        std::puts("probe_owned_target_unavailable");
        DestroyWindow(owned); UnregisterClassW(cls,instance); return 1;
    }
    const HHOOK hook=SetWindowsHookExW(WH_MOUSE_LL,mouse_hook,instance,0);
    if(!hook) {
        std::puts("probe_hook_registration_failed");
        DestroyWindow(owned); UnregisterClassW(cls,instance); return 1;
    }
    std::thread worker(dispatch_one);
    const ULONGLONG deadline=GetTickCount64()+2000;
    while(GetTickCount64()<deadline) {
        pump();
        if(done.load() && (unexpected.load() || inserted.load()!=1 ||
                          (hook_counts.seen!=0 && message_counts.seen!=0))) break;
        Sleep(5);
    }
    // Pump queued delivery once more, then permanently close observation.
    pump();
    observing.store(false);
    if(!done.load()) {
        // A stalled native dispatch must never outlive the owned fixture.
        // Terminate only this test process; no later movement or worker
        // continuation is authorized after the bounded deadline.
        unexpected.store(true);
        UnhookWindowsHookEx(hook);
        std::puts("probe_dispatch_not_finished");
        std::fflush(stdout);
        ExitProcess(1);
    }
    worker.join();
    UnhookWindowsHookEx(hook);
    POINT actual{};
    const bool reached=GetCursorPos(&actual) && same_point(actual,target);
    const bool valid=done.load() && dispatched.load() && inserted.load()==1 && reached &&
        hook_counts.seen==1 && hook_counts.injected==1 && hook_counts.lower==0 &&
        !unexpected.load() && message_counts.seen>=1;
    const bool exact=valid && hook_counts.exact==1 && message_counts.exact==message_counts.seen;
    print_counts("hook",hook_counts);
    // The message API does not expose low-level injection flags; report
    // only marker domains for that independent observation.
    std::printf("window_message_seen=%u window_message_exact=%u window_message_low32=%u "
                "window_message_sign_extended=%u window_message_zero=%u window_message_other=%u\n",
        message_counts.seen,message_counts.exact,message_counts.low32,message_counts.sign64,
        message_counts.zero,message_counts.other);
    std::printf("inserted=%u target_reached=%s unexpected=%s evidence_observed=%s exact_attribution=%s\n",
        inserted.load(),reached?"true":"false",unexpected.load()?"true":"false",
        valid?"true":"false",exact?"true":"false");
    DestroyWindow(owned); UnregisterClassW(cls,instance);
    if(!valid) return 1;  // Inconclusive, not a pass.
    return exact?0:2;      // Exact SDK probe versus observed marker mismatch.
}
