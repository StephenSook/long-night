// P2 / P3 probe: a q++-built PIE that calls every time function libwarp may need to own.
//
// P2 reads this binary's undefined dynamic symbols. P3 runs it under the
// p3_count.c preload: after each call it asks the preload (if loaded) which
// wrappers fired, so calls made inside libc and libc++ show up too.
//
// Probe code, not libwarp. Built with q++ -Vgcc_ntox86_64_cxx -std=c++20 -D_QNX_SOURCE.
#include <dlfcn.h>
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include <sys/select.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include <chrono>
#include <condition_variable>
#include <mutex>
#include <thread>

using step_fn = void (*)(const char *);
static step_fn g_step;

static void step(const char *label, long rc)
{
    printf("CALL %-36s rc=%ld\n", label, rc);
    fflush(stdout);
    if (g_step) g_step(label);
}

static timespec rel_ms(clockid_t c, long ms)
{
    timespec t{};
    clock_gettime(c, &t);
    t.tv_nsec += ms * 1000000L;
    t.tv_sec += t.tv_nsec / 1000000000L;
    t.tv_nsec %= 1000000000L;
    return t;
}

int main()
{
    g_step = reinterpret_cast<step_fn>(dlsym(RTLD_DEFAULT, "p3count_step"));
    printf("preload step hook %s\n", g_step ? "found" : "absent");
    if (g_step) g_step("start");

    timespec ts{};
    step("clock_gettime(MONOTONIC)", clock_gettime(CLOCK_MONOTONIC, &ts));
    step("clock_gettime(REALTIME)", clock_gettime(CLOCK_REALTIME, &ts));
    step("time()", static_cast<long>(time(nullptr) > 0));
    timeval tv{};
    step("gettimeofday()", gettimeofday(&tv, nullptr));
    step("clock_gettime_mon_ns()", static_cast<long>(clock_gettime_mon_ns() > 0));
    _Uint64t now = 0;
    step("ClockTime(MONOTONIC)", ClockTime(CLOCK_MONOTONIC, nullptr, &now));
    volatile _Uint64t cyc = ClockCycles();
    step("ClockCycles() [inline rdtsc]", static_cast<long>(cyc != 0));

    timespec d{0, 1000000};
    step("nanosleep(1ms)", nanosleep(&d, nullptr));
    step("clock_nanosleep(rel 1ms)", clock_nanosleep(CLOCK_MONOTONIC, 0, &d, nullptr));
    timespec a = rel_ms(CLOCK_MONOTONIC, 1);
    if (g_step) g_step("(setup)");
    step("clock_nanosleep(TIMER_ABSTIME)", clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &a, nullptr));
    step("usleep(1000)", usleep(1000));
    step("sleep(1)", sleep(1));

    timer_t tid{};
    sigevent ev{};
    SIGEV_NONE_INIT(&ev);
    step("timer_create(MONOTONIC)", timer_create(CLOCK_MONOTONIC, &ev, &tid));
    itimerspec its{};
    its.it_value.tv_sec = 600;
    step("timer_settime(600s)", timer_settime(tid, 0, &its, nullptr));
    timer_delete(tid);

    sem_t sem;
    sem_init(&sem, 0, 0);
    a = rel_ms(CLOCK_REALTIME, 1);
    if (g_step) g_step("(setup)");
    step("sem_timedwait(1ms)", sem_timedwait(&sem, &a) == -1 ? errno : 0);
    a = rel_ms(CLOCK_MONOTONIC, 1);
    if (g_step) g_step("(setup)");
    step("sem_clockwait(MONOTONIC 1ms)", sem_clockwait(&sem, CLOCK_MONOTONIC, &a) == -1 ? errno : 0);

    pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
    pthread_cond_t c = PTHREAD_COND_INITIALIZER;
    pthread_mutex_lock(&m);
    a = rel_ms(CLOCK_REALTIME, 1);
    if (g_step) g_step("(setup)");
    step("pthread_cond_timedwait(1ms)", pthread_cond_timedwait(&c, &m, &a));
    a = rel_ms(CLOCK_MONOTONIC, 1);
    if (g_step) g_step("(setup)");
    step("pthread_cond_clockwait(MONO 1ms)", pthread_cond_clockwait(&c, &m, CLOCK_MONOTONIC, &a));
    pthread_mutex_unlock(&m);
    a = rel_ms(CLOCK_REALTIME, 1);
    if (g_step) g_step("(setup)");
    step("pthread_mutex_timedlock(free)", pthread_mutex_timedlock(&m, &a));
    pthread_mutex_unlock(&m);

    step("poll(none, 1ms)", poll(nullptr, 0, 1));
    timeval stv{0, 1000};
    step("select(none, 1ms)", select(0, nullptr, nullptr, nullptr, &stv));

    sigset_t ss;
    sigemptyset(&ss);
    sigaddset(&ss, SIGUSR2);
    pthread_sigmask(SIG_BLOCK, &ss, nullptr);
    timespec one{0, 1000000};
    step("sigtimedwait(SIGUSR2, 1ms)", sigtimedwait(&ss, nullptr, &one) == -1 ? errno : 0);

    int chid = ChannelCreate(0);
    _Uint64t to = 1000000;
    char buf[16];
    // No output between these two: the armed timeout applies to the next kernel call only.
    int tt = TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, nullptr, &to, nullptr);
    int mr = MsgReceive(chid, buf, sizeof buf, nullptr) == -1 ? errno : 0;
    step("TimerTimeout(RECEIVE 1ms)+MsgReceive", tt == 0 ? mr : -1);

    int self = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    sigevent pev{};
    SIGEV_PULSE_INIT(&pev, self, SIGEV_PULSE_PRIO_INHERIT, 1, 0);
    step("MsgRegisterEvent(self coid)", MsgRegisterEvent(&pev, self) == -1 ? errno : 0);
    step("MsgDeliverEvent(bad rcvid)", MsgDeliverEvent(0, &pev) == -1 ? errno : 0);
    ConnectDetach(self);
    ChannelDestroy(chid);

    dispatch_t *dpp = dispatch_create_channel(-1, 0);
    step("dispatch_create_channel(-1,0)", dpp != nullptr);
    if (dpp) dispatch_destroy(dpp);

    using namespace std::chrono;
    step("steady_clock::now()", steady_clock::now().time_since_epoch().count() > 0);
    step("system_clock::now()", system_clock::now().time_since_epoch().count() > 0);
    std::this_thread::sleep_for(milliseconds(1));
    step("this_thread::sleep_for(1ms)", 0);
    std::this_thread::sleep_until(steady_clock::now() + milliseconds(1));
    step("this_thread::sleep_until(steady)", 0);
    {
        std::mutex mx;
        std::condition_variable cv;
        std::unique_lock<std::mutex> lk(mx);
        auto st = cv.wait_for(lk, milliseconds(1));
        step("condition_variable::wait_for(1ms)", st == std::cv_status::timeout);
        st = cv.wait_until(lk, system_clock::now() + milliseconds(1));
        step("condition_variable::wait_until(sys)", st == std::cv_status::timeout);
    }
    {
        std::timed_mutex tm;
        tm.lock();
        std::thread th([&] { bool ok = tm.try_lock_for(milliseconds(1)); (void)ok; });
        th.join();
        tm.unlock();
        step("timed_mutex::try_lock_for(1ms)", 0);
    }
    printf("done\n");
    return 0;
}
