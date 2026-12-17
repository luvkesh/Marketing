"""Scheduled tasks and saved reports: a person asks for routine work at a set time (a results
report every Monday, a trend check every day, a research question every month), and the
runner does it as that person, with that person's permissions at the time it runs.

The kinds are a catalogue in code (``kinds``); each calls existing services only and none has
an external side effect. ``api`` is the public interface (routes and the chat assistant).
"""
