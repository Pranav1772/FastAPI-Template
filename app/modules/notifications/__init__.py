"""Outgoing notifications (email).

service.py    NotificationService: what to send, queued on the `emails` queue
tasks.py      notifications.send_email: renders + sends, retried on SMTP errors
templates.py  Jinja2 rendering; templates/<name>/{subject.txt,body.txt,body.html}
sender.py     SMTP sender (or a logging sender when EMAIL_ENABLED=false)
"""
