#import <Foundation/Foundation.h>
#import <CoreAudio/CoreAudio.h>
#include <unistd.h>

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
