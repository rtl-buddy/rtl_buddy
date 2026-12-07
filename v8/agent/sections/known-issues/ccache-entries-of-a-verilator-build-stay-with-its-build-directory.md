## ccache entries of a Verilator build stay with its build directory

If Clang says `V<top>__Syms.h` was modified after a precompiled header was built, check whether ccache reused the header from another build directory. RTL Buddy sets `CCACHE_NAMESPACE` per build directory unless you set it yourself. An empty or shared value can cause this error. On ccache older than 4.8, disable ccache for the run with `CCACHE_DISABLE=1 rb test`.
