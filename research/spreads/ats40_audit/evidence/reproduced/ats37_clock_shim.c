#define _GNU_SOURCE
#include <time.h>
#include <sys/time.h>
#include <dlfcn.h>
#include <stddef.h>
static const time_t FIXED = 1798034400; /* 2026-12-23T14:00:00Z */
int clock_gettime(clockid_t clk, struct timespec *ts) {
    if (clk == CLOCK_REALTIME) { ts->tv_sec = FIXED; ts->tv_nsec = 0; return 0; }
    static int (*real)(clockid_t, struct timespec *) = 0;
    if (!real) real = dlsym(RTLD_NEXT, "clock_gettime");
    return real(clk, ts);
}
time_t time(time_t *t) { if (t) *t = FIXED; return FIXED; }
int gettimeofday(struct timeval *tv, void *tz) {
    (void)tz; if (tv) { tv->tv_sec = FIXED; tv->tv_usec = 0; } return 0;
}
