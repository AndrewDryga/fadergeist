#import <AVFoundation/AVFoundation.h>
#import <Foundation/Foundation.h>
#include <Python.h>
#include <stdatomic.h>
#include <string.h>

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
int main(int argc, char **argv) {
    @autoreleasepool {
        BOOL configure = argc > 1 && strcmp(argv[1], "--configure") == 0;
        BOOL selfTest = argc == 2 && strcmp(argv[1], "--self-test") == 0;
        if (!configure && !selfTest && argc > 1) {
            fprintf(stderr, "Usage: Fadergeist [--configure [--check | --list] | --self-test]\n");
            return 2;
        }
        NSString *entry = configure ? @"devices" : @"on_demand";
        if (selfTest) entry = @"self_test";
        NSString *script = [[NSBundle mainBundle] pathForResource:entry ofType:@"py"];
        if (!script) return 2;
        setenv("OPENBLAS_NUM_THREADS","1",1);
        setenv("VECLIB_MAXIMUM_THREADS","1",1);
        char *args[argc + 6];
        int n = 0;
        args[n++] = "/opt/homebrew/opt/python@3.14/bin/python3.14";
        args[n++] = "-E";
        args[n++] = "-s";
        args[n++] = "-B";
        args[n++] = "-u";
        args[n++] = (char *)script.fileSystemRepresentation;
        for (int i = 2; i < argc; i++) args[n++] = argv[i];
        args[n] = NULL;
        return Py_BytesMain(n, args);
    }
}
