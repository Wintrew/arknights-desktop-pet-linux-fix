#import <AppKit/AppKit.h>
#import <ApplicationServices/ApplicationServices.h>
#import <IOKit/hidsystem/ev_keymap.h>
#include <libproc.h>
#include <string.h>

// AppKit reports the destination's operation even for other applications.
// A Qt internal drop event is only available when the recipient is a Qt
// window in this process.
@interface PetFileDrag : NSObject <NSDraggingSource>
@property NSInteger result;
@end
@implementation PetFileDrag
- (NSDragOperation)draggingSession:(NSDraggingSession *)session
        sourceOperationMaskForDraggingContext:(NSDraggingContext)context {
    return NSDragOperationCopy | NSDragOperationLink;
}
- (void)draggingSession:(NSDraggingSession *)session endedAtPoint:(NSPoint)point
        operation:(NSDragOperation)operation {
    self.result = operation != NSDragOperationNone;
    [self release];  // The session can outlive the Qt event loop at shutdown.
}
@end

void *pet_begin_file_drag(const char **paths, int count, const char *token) {
    @autoreleasepool {
        NSEvent *event = NSApp.currentEvent;
        NSView *view = event.window.contentView;
        if (!view || count < 1 || (event.type != NSEventTypeLeftMouseDragged &&
                                    event.type != NSEventTypeLeftMouseDown)) return NULL;
        NSPoint origin = [view convertPoint:event.locationInWindow fromView:nil];
        NSMutableArray *items = [NSMutableArray arrayWithCapacity:count];
        for (int i = 0; i < count; ++i) {
            NSString *path = [NSFileManager.defaultManager stringWithFileSystemRepresentation:paths[i] length:strlen(paths[i])];
            NSURL *url = [NSURL fileURLWithPath:path];
            NSPasteboardItem *writer = [[[NSPasteboardItem alloc] init] autorelease];
            [writer setString:url.absoluteString forType:NSPasteboardTypeFileURL];
            if (i == 0) {
                // Qt's QMacMimeAny spelling of our private shelf MIME type.
                [writer setData:[NSData dataWithBytes:token length:strlen(token)]
                        forType:@"com.trolltech.anymime.application--x-ark-desktop-pet-file-shelf"];
            }
            NSDraggingItem *item = [[[NSDraggingItem alloc] initWithPasteboardWriter:writer] autorelease];
            [item setDraggingFrame:NSMakeRect(origin.x-16, origin.y-16, 32, 32)
                          contents:[NSWorkspace.sharedWorkspace iconForFile:path]];
            [items addObject:item];
        }
        PetFileDrag *source = [[PetFileDrag alloc] init];
        source.result = -1;
        [source retain];
        [view beginDraggingSessionWithItems:items event:event source:source];
        return source;
    }
}

int pet_file_drag_result(PetFileDrag *source) { return (int)source.result; }
void pet_release_file_drag(PetFileDrag *source) { [source release]; }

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

// Restacking passive overlays must not activate the app, unhide it or move
// windows between Spaces. QWidget::winId() is an NSView on Cocoa.
void pet_raise_overlay(void *view) {
    NSWindow *window = [(__bridge NSView *)view window];
    if (window.visible) [window orderFrontRegardless];
}

// Reveal the existing panel without making it key or reordering the host's windows.
void pet_reveal_here(void *view) {
    NSWindow *window = [(__bridge NSView *)view window];
    if (!window) return;
    // A floating pet can accompany a full-screen app or a Stage Manager set.
    NSWindowCollectionBehavior overlay = (window.collectionBehavior &
        ~(NSWindowCollectionBehaviorFullScreenPrimary | NSWindowCollectionBehaviorFullScreenNone |
          NSWindowCollectionBehaviorPrimary | NSWindowCollectionBehaviorAuxiliary)) |
        NSWindowCollectionBehaviorFullScreenAuxiliary | NSWindowCollectionBehaviorCanJoinAllApplications;
    window.collectionBehavior = (overlay & ~NSWindowCollectionBehaviorCanJoinAllSpaces) |
        NSWindowCollectionBehaviorMoveToActiveSpace;
    if (NSApp.hidden) [NSApp unhideWithoutActivation];
    if (window.miniaturized) [window deminiaturize:nil];
    [window orderFrontRegardless];
    window.collectionBehavior = overlay;
}

// Keep the sprite's alpha compositing independent of the input region.
void pet_set_mouse_ignored(void *view, int ignore) {
    NSWindow *window = [(__bridge NSView *)view window];
    BOOL ignored = ignore != 0;
    if (window && window.ignoresMouseEvents != ignored) window.ignoresMouseEvents = ignored;
}

typedef void (*PetMouseMoved)(void);

void *pet_watch_mouse(PetMouseMoved moved) {
    @autoreleasepool {
        NSEventMask mask = NSEventMaskMouseMoved | NSEventMaskLeftMouseDragged |
                           NSEventMaskRightMouseDragged | NSEventMaskOtherMouseDragged;
        NSMutableArray *monitors = [[NSMutableArray alloc] initWithCapacity:2];
        id local = [NSEvent addLocalMonitorForEventsMatchingMask:mask handler:^NSEvent *(NSEvent *event) {
            moved();
            return event;
        }];
        id global = [NSEvent addGlobalMonitorForEventsMatchingMask:mask handler:^(NSEvent *event) {
            moved();
        }];
        if (local) [monitors addObject:local];
        if (global) [monitors addObject:global];
        return monitors;
    }
}

void pet_unwatch_mouse(NSArray *monitors) {
    for (id monitor in monitors) [NSEvent removeMonitor:monitor];
    [monitors release];
}

int pet_host_layer(void *view, uint32_t host, int restoreLevel) {
    @autoreleasepool {
        NSWindow *window = [(__bridge NSView *)view window];
        if (!window) return restoreLevel;
        NSInteger previous = window.level;
        if (host) {
            if (window.level != NSNormalWindowLevel) window.level = NSNormalWindowLevel;
            if (window.visible) [window orderWindow:NSWindowAbove relativeTo:host];
        } else {
            window.level = restoreLevel;
        }
        return (int)previous;
    }
}

int pet_window_exists(uint32_t host) {
    @autoreleasepool {
        // IncludingWindow enumerates only on-screen windows. A description
        // requested by ID survives miniaturization and leaving this Space.
        const void *value = (const void *)(uintptr_t)host;
        CFArrayRef ids = CFArrayCreate(NULL, &value, 1, NULL);
        CFArrayRef descriptions = CGWindowListCreateDescriptionFromArray(ids);
        CFRelease(ids);
        if (!descriptions) return 0;
        BOOL exists = CFArrayGetCount(descriptions) > 0;
        CFRelease(descriptions);
        return exists;
    }
}

#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>

// Only the narrow ring emits extended linear light. AppKit keeps the regular
// SDR sprite and all desktop UI in their own compositing layers.
int pet_halo_edr(void *nativeView, double x, double y, double w, double h) {
    static char key;
    NSView *view = (__bridge NSView *)nativeView;
    CALayer *layer = objc_getAssociatedObject(view, &key);
    NSString *appearance = [view.effectiveAppearance bestMatchFromAppearancesWithNames:
                             @[NSAppearanceNameDarkAqua, NSAppearanceNameAqua]];
    if (w <= 0 || !view.layer || ![appearance isEqual:NSAppearanceNameDarkAqua] ||
        view.window.screen.maximumPotentialExtendedDynamicRangeColorComponentValue <= 1.) {
        [layer removeFromSuperlayer];
        objc_setAssociatedObject(view, &key, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
        return 0;
    }
    if (!layer) {
        const int width=96, height=28;
        float pixels[width*height*4];
        for (int j=0;j<height;j++) for (int i=0;i<width;i++) {
            double r=hypot((i+.5-width*.5)/(width*.48),(j+.5-height*.5)/(height*.43));
            float a=.9*fmax(0.,1.-fabs(r-.89)/.11);
            float *p=pixels+4*(j*width+i);
            p[0]=1.16*a; p[1]=1.10*a; p[2]=1.02*a; p[3]=a;
        }
        NSData *data=[NSData dataWithBytes:pixels length:sizeof(pixels)];
        CGDataProviderRef source=CGDataProviderCreateWithCFData((CFDataRef)data);
        CGColorSpaceRef space=CGColorSpaceCreateWithName(kCGColorSpaceExtendedLinearSRGB);
        CGImageRef image=CGImageCreate(width,height,32,128,width*16,space,kCGBitmapFloatComponents |
                      kCGBitmapByteOrder32Host | kCGImageAlphaPremultipliedLast,source,NULL,true,kCGRenderingIntentDefault);
        layer=[CALayer layer];
        layer.wantsExtendedDynamicRangeContent=YES;
        layer.contents=(id)image;
        CGImageRelease(image); CGColorSpaceRelease(space); CGDataProviderRelease(source);
        [view.layer addSublayer:layer];
        objc_setAssociatedObject(view,&key,layer,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    }
    [CATransaction begin]; [CATransaction setDisableActions:YES];
    layer.frame=CGRectMake(x,view.layer.geometryFlipped ? y : view.bounds.size.height-y-h,w,h);
    [CATransaction commit];
    return 1;
}
