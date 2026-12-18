"""Background processing: Celery worker + beat scheduler.

app/worker/celery_app.py  the Celery instance (`celery -A app.worker.celery_app ...`)
app/worker/queues.py      queue names + task -> queue routing
app/worker/schedule.py    periodic jobs run by beat
app/worker/signals.py     logging setup + request-id propagation
app/worker/tasks.py       system tasks (ping)
app/modules/<name>/tasks.py  feature tasks live next to their module
"""
