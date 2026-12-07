#import <Foundation/Foundation.h>
#import <CoreAudio/CoreAudio.h>
#include <unistd.h>
#include <stdint.h>

// macOS 15 Core Audio process properties. Only active input clients count.
static AudioObjectPropertyAddress addr(AudioObjectPropertySelector key, AudioObjectPropertyScope scope) {
    return (AudioObjectPropertyAddress){key, scope, kAudioObjectPropertyElementMain};
}
static NSData *objects(AudioObjectID obj, AudioObjectPropertyAddress property) {
    UInt32 size = 0;
    if (AudioObjectGetPropertyDataSize(obj, &property, 0, NULL, &size) || !size) return nil;
    NSMutableData *data = [NSMutableData dataWithLength:size];
    if (AudioObjectGetPropertyData(obj, &property, 0, NULL, &size, data.mutableBytes)) return nil;
    data.length = size;
    return data;
}
static UInt32 number(AudioObjectID obj, AudioObjectPropertySelector key) {
    UInt32 value = 0, size = sizeof(value);
    AudioObjectPropertyAddress property = addr(key, kAudioObjectPropertyScopeGlobal);
    if (AudioObjectGetPropertyData(obj, &property, 0, NULL, &size, &value)) return 0;
    return value;
}
static NSString *stringValue(AudioObjectID obj, AudioObjectPropertySelector key) {
    CFStringRef ref = NULL;
    UInt32 size = sizeof(ref);
    AudioObjectPropertyAddress property = addr(key, kAudioObjectPropertyScopeGlobal);
    if (AudioObjectGetPropertyData(obj, &property, 0, NULL, &size, &ref)) return nil;
    return CFBridgingRelease(ref);
}
// Subscribe before checking availability so a reconnection between the check
// and the wait is retained by the semaphore.
static dispatch_semaphore_t deviceChanges(void) {
    static dispatch_once_t once;
    static dispatch_semaphore_t changed;
    dispatch_once(&once, ^{
        dispatch_semaphore_t event = dispatch_semaphore_create(0);
        AudioObjectPropertyAddress a = addr(kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal);
        OSStatus status = AudioObjectAddPropertyListenerBlock(kAudioObjectSystemObject, &a,
            dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^(UInt32 count, const AudioObjectPropertyAddress *properties) {
                dispatch_semaphore_signal(event);
            });
        if (status == noErr) changed = event;
    });
    return changed;
}

int deskDeviceAvailable(const char *name, int input) {
    @autoreleasepool {
        deviceChanges();
        NSString *wanted = [NSString stringWithUTF8String:name];
        NSData *list = objects(kAudioObjectSystemObject, addr(kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal));
        const AudioObjectID *devices = list.bytes;
        for (NSUInteger i = 0; i < list.length / sizeof(*devices); i++) {
            AudioObjectID device = devices[i];
            if (![stringValue(device, kAudioObjectPropertyName) isEqualToString:wanted]) continue;
            AudioObjectPropertyAddress streams = addr(kAudioDevicePropertyStreams,
                input ? kAudioDevicePropertyScopeInput : kAudioDevicePropertyScopeOutput);
            if (number(device, kAudioDevicePropertyDeviceIsAlive) && objects(device, streams).length) return 1;
        }
        return 0;
    }
}

void deskWaitForDevices(void) {
    dispatch_semaphore_t changed = deviceChanges();
    if (!changed) { sleep(5); return; }
    // Also notice saved settings changes and recover if Core Audio misses an event.
    dispatch_semaphore_wait(changed, dispatch_time(DISPATCH_TIME_NOW, 15 * NSEC_PER_SEC));
    while (dispatch_semaphore_wait(changed, DISPATCH_TIME_NOW) == 0) {}
}

// PortAudio caches device handles at initialization. A physical topology change
// requires a fresh host. Our own temporary tap must not trigger that restart.
uint64_t deskAudioDevices(void) {
    @autoreleasepool {
        NSData *list = objects(kAudioObjectSystemObject,
            addr(kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal));
        const AudioObjectID *devices = list.bytes;
        uint64_t hash = UINT64_C(14695981039346656037);
        for (NSUInteger i = 0; i < list.length / sizeof(*devices); i++) {
            NSString *name = stringValue(devices[i], kAudioObjectPropertyName);
            if ([name isEqualToString:@"Fadergeist speaker reference"] ||
                [name isEqualToString:@"Desk Mic speaker reference"]) continue;
            hash ^= devices[i];
            hash *= UINT64_C(1099511628211);
        }
        return hash;
    }
}
int deskMicNeeded(void) {
    @autoreleasepool {
        NSData *list = objects(kAudioObjectSystemObject, addr(kAudioHardwarePropertyProcessObjectList, kAudioObjectPropertyScopeGlobal));
        const AudioObjectID *procs = list.bytes;
        for (NSUInteger i = 0; i < list.length / sizeof(*procs); i++) {
            AudioObjectID proc = procs[i];
            if (!number(proc, kAudioProcessPropertyIsRunningInput)) continue;
            UInt32 pid = number(proc, kAudioProcessPropertyPID);
            if (pid == (UInt32)getpid()) continue;
            NSData *inputs = objects(proc, addr(kAudioProcessPropertyDevices, kAudioObjectPropertyScopeInput));
            const AudioObjectID *devs = inputs.bytes;
            for (NSUInteger j = 0; j < inputs.length / sizeof(*devs); j++) {
                NSString *name = stringValue(devs[j], kAudioObjectPropertyName);
#ifdef PROBE
                printf("pid %u %s input %s\n", pid, stringValue(proc, kAudioProcessPropertyBundleID).UTF8String ?: "", name.UTF8String ?: "");
#endif
                if ([name isEqualToString:@"BlackHole 16ch"]) return 1;
            }
        }
        return 0;
    }
}
#ifdef PROBE
int main(void){ printf("demand %d\n", deskMicNeeded()); }
#endif
