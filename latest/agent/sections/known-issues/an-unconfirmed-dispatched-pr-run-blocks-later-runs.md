## An unconfirmed dispatched P&R run blocks later runs

A later P&R run of the same configuration is refused while jobs from an earlier [dispatched run](https://rtl-buddy.github.io/rtl_buddy/latest/concepts/pnr/#dispatch-the-stages-to-slurm) may still be queued. Run from a host where `squeue` works. Once the jobs have ended, you can remove the `checkpoints/<run id>/dispatch/` directory named in the refusal.
