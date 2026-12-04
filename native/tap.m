#import <Foundation/Foundation.h>
#import <CoreAudio/CoreAudio.h>
#import <CoreAudio/AudioHardwareTapping.h>
#import <CoreAudio/CATapDescription.h>
#include <mach/mach_time.h>
#include <pthread.h>
#include <stdint.h>
#include <math.h>
#include <string.h>
#include <unistd.h>

// Small in-memory reference buffer. The callback only reads the speaker stream.
#define CAPACITY 131072
static struct { float left,right; int64_t tick; } ring[CAPACITY];
static pthread_mutex_t guard = PTHREAD_MUTEX_INITIALIZER;
static AudioObjectID tap = kAudioObjectUnknown, aggregate = kAudioObjectUnknown;
static AudioDeviceIOProcID io = NULL;
static double secondsPerTick, inputRate;
static AudioObjectPropertyAddress address(AudioObjectPropertySelector selector) {
    return (AudioObjectPropertyAddress){selector,kAudioObjectPropertyScopeGlobal,kAudioObjectPropertyElementMain};
}
static BOOL property(AudioObjectID id, AudioObjectPropertySelector selector, void *dst, UInt32 size) {
    AudioObjectPropertyAddress a = address(selector);
    return !AudioObjectGetPropertyData(id,&a,0,NULL,&size,dst);
}
static NSString *textProperty(AudioObjectID id, AudioObjectPropertySelector sel) {
    CFStringRef value = NULL;
    if (!property(id,sel,&value,sizeof(value))) return nil;
    return CFBridgingRelease(value);
}
static NSString *speakerUID(NSString *name) {
    AudioObjectPropertyAddress a = address(kAudioHardwarePropertyDevices);
    UInt32 n=0; if (AudioObjectGetPropertyDataSize(kAudioObjectSystemObject,&a,0,NULL,&n)) return nil;
    NSMutableData *buf=[NSMutableData dataWithLength:n];
    if (AudioObjectGetPropertyData(kAudioObjectSystemObject,&a,0,NULL,&n,buf.mutableBytes)) return nil;
    const AudioObjectID *ids=buf.bytes;
    for (UInt32 i=0;i<n/sizeof(*ids);i++) {
        if (![textProperty(ids[i],kAudioObjectPropertyName) isEqualToString:name]) continue;
        AudioObjectPropertyAddress streams = {kAudioDevicePropertyStreams,
            kAudioDevicePropertyScopeOutput, kAudioObjectPropertyElementMain};
        UInt32 size = 0;
        if (!AudioObjectGetPropertyDataSize(ids[i], &streams, 0, NULL, &size) && size > 0)
            return textProperty(ids[i],kAudioDevicePropertyDeviceUID);
    }
    return nil;
}
int deskSpeakerAvailable(const char *speakerName) {
    @autoreleasepool {
        return speakerUID([NSString stringWithUTF8String:speakerName]) != nil;
    }
}
static OSStatus receive(AudioDeviceID dev,const AudioTimeStamp *now,const AudioBufferList *in,
                        const AudioTimeStamp *inputTime,AudioBufferList *out,
                        const AudioTimeStamp *outputTime,void *ctx) {
    if (!in || !in->mNumberBuffers || !(inputTime->mFlags & kAudioTimeStampHostTimeValid)) return noErr;
    const AudioBuffer *a=&in->mBuffers[0]; const float *l=a->mData;
    if (!l || !a->mNumberChannels) return noErr;
    UInt32 stride=a->mNumberChannels, rs=stride;
    const float *r=l;
    UInt32 frames=a->mDataByteSize/(sizeof(float)*stride);
    if (stride>=2) r=l+1;
    else if(in->mNumberBuffers>=2 && in->mBuffers[1].mData && in->mBuffers[1].mNumberChannels) {
        const AudioBuffer *b=&in->mBuffers[1]; r=b->mData; rs=b->mNumberChannels;
        frames=MIN(frames,b->mDataByteSize/(sizeof(float)*rs));
    }
    if (pthread_mutex_trylock(&guard)) return noErr;
    int64_t base=llround(inputTime->mHostTime*secondsPerTick*inputRate);
    for (UInt32 i=0;i<frames;i++) {
        int64_t t=base+i; unsigned j=(unsigned)t&(CAPACITY-1);
        ring[j].left=l[i*stride]; ring[j].right=r[i*rs];ring[j].tick=t;
    }
    pthread_mutex_unlock(&guard);
    return noErr;
}
void deskEchoStop(void) {
    if (io) {AudioDeviceStop(aggregate,io);AudioDeviceDestroyIOProcID(aggregate,io);io=NULL;}
    if (aggregate) {AudioHardwareDestroyAggregateDevice(aggregate); aggregate=0;}
    if (tap) {AudioHardwareDestroyProcessTap(tap);tap=0;}
    pthread_mutex_lock(&guard);memset(ring,0,sizeof(ring));pthread_mutex_unlock(&guard);
}
int deskEchoStart(const char *speakerName) {
    @autoreleasepool {
        if(io) return 0;
        NSString *uid=speakerUID([NSString stringWithUTF8String:speakerName]); if(!uid) return -1;
        CATapDescription *desc=[[CATapDescription alloc] initExcludingProcesses:@[] andDeviceUID:uid withStream:0];
        desc.name=@"Fadergeist speaker reference";
        desc.privateTap=YES;desc.muteBehavior=CATapUnmuted;
        OSStatus err=AudioHardwareCreateProcessTap(desc,&tap);
        if(err) {deskEchoStop();return err;}
        AudioStreamBasicDescription fmt={0};
        if (!property(tap,kAudioTapPropertyFormat,&fmt,sizeof(fmt)) || fmt.mFormatID!=kAudioFormatLinearPCM ||
           !(fmt.mFormatFlags&kAudioFormatFlagIsFloat) || fmt.mBitsPerChannel!=32 ||
           fmt.mSampleRate<16000 || fmt.mSampleRate>192000) {deskEchoStop();return -2;}
        inputRate=fmt.mSampleRate;
        mach_timebase_info_data_t info; mach_timebase_info(&info);
        secondsPerTick=(double)info.numer/info.denom/1e9;
        NSDictionary *config=@{ @kAudioAggregateDeviceNameKey:@"Fadergeist speaker reference",
           @kAudioAggregateDeviceUIDKey:NSUUID.UUID.UUIDString, @kAudioAggregateDeviceIsPrivateKey:@YES,
           @kAudioAggregateDeviceTapAutoStartKey:@YES,
           @kAudioAggregateDeviceTapListKey:@[@{ @kAudioSubTapUIDKey:desc.UUID.UUIDString,
                                                @kAudioSubTapDriftCompensationKey:@YES }] };
        err=AudioHardwareCreateAggregateDevice((__bridge CFDictionaryRef)config,&aggregate);
        if(!err) err=AudioDeviceCreateIOProcID(aggregate,receive,NULL,&io);
        if(!err) err=AudioDeviceStart(aggregate,io);
        if(err) deskEchoStop();
        return err;
    }
}
// The reader asks for the reference for the exact capture times of a microphone block.
int deskEchoRead(double start, double sampleStep, unsigned count, float *dst) {
    int found=0;
    if (!io || pthread_mutex_trylock(&guard)) {memset(dst,0,count*2*sizeof(float));return 0;}
    double origin=start*inputRate, step=sampleStep*inputRate;
    for(unsigned i=0;i<count;i++){
        double pos=origin+i*step;int64_t t=(int64_t)floor(pos);
        unsigned a=(unsigned)t&(CAPACITY-1),b=(a+1)&(CAPACITY-1);
        float f=(float)(pos-t);
        if(ring[a].tick==t && ring[b].tick==t+1){
            dst[2*i]=ring[a].left+f*(ring[b].left-ring[a].left);
            dst[2*i+1]=ring[a].right+f*(ring[b].right-ring[a].right);
            found++;
        } else dst[2*i]=dst[2*i+1]=0;
    }
    pthread_mutex_unlock(&guard);return found;
}
