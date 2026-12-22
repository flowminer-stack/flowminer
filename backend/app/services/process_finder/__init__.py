"""Find the process in a source and suggest how to turn it into an event log.

``source``   reads tables, from a connector or from uploaded files
``plan``     what a suggestion is: tables, links, steps, names
``trial``    tries a plan on a few whole cases
``agent``    lets the configured AI model look around and suggest a plan
``extract``  builds the full log from an approved plan
``runner``   runs the agent for a stored run, with progress
"""
