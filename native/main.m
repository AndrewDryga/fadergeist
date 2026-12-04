#import <AVFoundation/AVFoundation.h>
#import <Foundation/Foundation.h>
#include <Python.h>
#include <stdatomic.h>

// Avoid blocking the Core Audio client while a privacy prompt is on screen.
int deskMicPermission(void) {
    @autoreleasepool {
        AVAuthorizationStatus state = [AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeAudio];
        static atomic_bool asked = false;
        if (state == AVAuthorizationStatusNotDetermined && !atomic_exchange(&asked, true)) {
            [AVCaptureDevice requestAccessForMediaType:AVMediaTypeAudio completionHandler:^(BOOL granted) {}];
        }
        return (int)state;
    }
}
int main(void) {
    @autoreleasepool {
        NSString *script = [[NSBundle mainBundle] pathForResource:@"on_demand" ofType:@"py"];
        if (!script) return 2;
        setenv("OPENBLAS_NUM_THREADS","1",1);
        setenv("VECLIB_MAXIMUM_THREADS","1",1);
        setenv("PYTHONDONTWRITEBYTECODE","1",1);
        char *argv[] = {"/opt/homebrew/opt/python@3.14/bin/python3.14", "-B", "-u", (char *)script.fileSystemRepresentation, NULL};
        return Py_BytesMain(4, argv);
    }
}
