## The mapped-run ABC script leaves out two steps of Yosys' default

The default Liberty-mapped script omits `&fraig -x`, which can stall on deep arithmetic, and `dc2`, which turns log-depth carry networks into ripple chains. To try the Yosys default, set `abc-script: "strash; &get -n; &fraig -x; &put; scorr; dc2; dretime; strash; &get -n; &dch -f; &nf {D}; &put"`. rtl_buddy#973 tracks this deviation. [ABC settings](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/synthesis/#choose-the-mapped-run-abc-script)
