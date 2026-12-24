**The worker's log no longer shows a job's arguments**
(https://github.com/Richard-Lynch/template-core/issues/337). procrastinate wrote them on the line of
every job that failed and, at info and debug level, on nearly every line about a job, in the app that
defers it too. The lines stay, with the job's name, ID, status, duration and error. The update does
this for an existing repo (`observability.py`), with nothing to change by hand. To see a job's
arguments, look up its ID in the `procrastinate_jobs` table. `Job.call_string` and
`Job.log_context()` leave them out in your own code too: use `job.task_kwargs`. An error's own
message and a task's return value are still logged, so pass a job an ID rather than the data:
`docs/template/python.md` says more.
