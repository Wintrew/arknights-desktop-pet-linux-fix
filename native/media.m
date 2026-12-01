#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import <IOKit/hidsystem/ev_keymap.h>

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
