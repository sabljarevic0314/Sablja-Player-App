// Gives the phone's storage back what lies in the middle of a file. Java has no call for it.
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <jni.h>
#include <linux/falloc.h>
#include <unistd.h>

JNIEXPORT jint JNICALL
Java_com_sablja_player_Holes_give(JNIEnv *env, jclass self, jstring path, jlong start, jlong length) {
    (void) self;
    const char *name = (*env)->GetStringUTFChars(env, path, NULL);
    if (!name) return ENOMEM;
    int fd = open(name, O_RDWR | O_CLOEXEC);
    int trouble = fd < 0 ? errno : 0;
    (*env)->ReleaseStringUTFChars(env, path, name);
    if (fd < 0) return trouble;
    if (fallocate64(fd, FALLOC_FL_PUNCH_HOLE | FALLOC_FL_KEEP_SIZE, start, length)) trouble = errno;
    close(fd);
    return trouble;
}
