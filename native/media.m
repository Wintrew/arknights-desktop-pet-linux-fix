#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import <IOKit/hidsystem/ev_keymap.h>
#include <libproc.h>
#include <string.h>

// Send the same pair of auxiliary events as the keyboard's media keys.
int send_media_key(int index) {
    static const int keys[] = {NX_KEYTYPE_REWIND, NX_KEYTYPE_PLAY, NX_KEYTYPE_FAST};
    if (index < 0 || index > 2) return 0;
    @autoreleasepool {
        if (!CGPreflightPostEventAccess()) {
            // Ask TCC about this running application, so System Settings can
            // present its identity in Accessibility. The decision is asynchronous.
            static BOOL prompted = NO;
            NSDictionary *options = @{(__bridge NSString *)kAXTrustedCheckOptionPrompt: @(!prompted)};
            BOOL trusted = AXIsProcessTrustedWithOptions((__bridge CFDictionaryRef)options);
            if (!trusted) {
                if (prompted) {
                    NSURL *pane = [NSURL URLWithString:@"x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"];
                    [NSWorkspace.sharedWorkspace openURL:pane];
                }
                prompted = YES;
                return -1;
            }
            if (!CGRequestPostEventAccess()) return -1;
        }
        for (int down = 1; down >= 0; --down) {
            int flags = down ? 0xa00 : 0xb00;
            NSEvent *event = [NSEvent otherEventWithType:NSEventTypeSystemDefined
                location:NSZeroPoint modifierFlags:flags timestamp:NSProcessInfo.processInfo.systemUptime
                windowNumber:0 context:nil subtype:8 data1:(keys[index] << 16) | flags data2:-1];
            if (!event.CGEvent) return 0;
            CGEventPost(kCGHIDEventTap, event.CGEvent);
        }
    }
    return 1;
}

// CGWindowListCopyWindowInfo exposes window frames without capturing pixels.
typedef struct { uint32_t id; int x, y, w, h, seatable; } PetWindow;
int pet_visible_windows(PetWindow *out, int capacity) {
    @autoreleasepool {
        CFArrayRef list = CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly |
                                                       kCGWindowListExcludeDesktopElements, kCGNullWindowID);
        if (!list) return 0;
        int count = 0;
        for (NSDictionary *info in (__bridge NSArray *)list) {
            NSInteger layer = [info[(id)kCGWindowLayer] integerValue];
            pid_t pid = [info[(id)kCGWindowOwnerPID] intValue];
            if (layer < 0 || layer > CGWindowLevelForKey(kCGPopUpMenuWindowLevelKey) ||
                pid == NSProcessInfo.processInfo.processIdentifier ||
                [info[(id)kCGWindowAlpha] doubleValue] <= .01)
                continue;
            // The Dock owns a transparent display-sized input surface. Look
            // up the executable rather than the localized owner name (程序坞).
            // proc_name is safe on the worker without a Launch Services call.
            char executable[PROC_PIDPATHINFO_MAXSIZE];
            if (proc_name(pid, executable, sizeof(executable)) > 0 &&
                (!strcmp(executable, "Dock") || !strcmp(executable, "WindowManager") ||
                 !strcmp(executable, "WindowServer")))
                continue;
            CGRect bounds;
            if (!CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)info[(id)kCGWindowBounds], &bounds)
                || CGRectIsEmpty(bounds)) continue;
            CGRect r = CGRectIntegral(bounds);
            if (count < capacity)
                out[count] = (PetWindow){[info[(id)kCGWindowNumber] unsignedIntValue],
                                        (int)r.origin.x, (int)r.origin.y, (int)r.size.width, (int)r.size.height,
                                        layer == CGWindowLevelForKey(kCGNormalWindowLevelKey)};
            ++count;
        }
        CFRelease(list);
        return count;
    }
}
