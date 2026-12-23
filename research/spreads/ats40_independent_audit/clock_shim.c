#define _GNU_SOURCE
#include <time.h>
#include <sys/time.h>
#include <stddef.h>
#include <dlfcn.h>
static const time_t FIXED = 1798034400LL;
int clock_gettime(clockid_t clk_id, struct timespec *tp) {
    if (clk_id == CLOCK_REALTIME) { tp->tv_sec = FIXED; tp->tv_nsec = 0; return 0; }
    int (*real_fn)(clockid_t, struct timespec *) = dlsym(RTLD_NEXT, "clock_gettime");
    return real_fn(clk_id, tp);
}
time_t time(time_t *t) { if (t) *t = FIXED; return FIXED; }
int gettimeofday(struct timeval *tv, void *tz) { (void)tz; tv->tv_sec = FIXED; tv->tv_usec = 0; return 0; }
