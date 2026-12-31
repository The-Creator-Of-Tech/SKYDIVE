"""Offline replay of public URLs actually observed in Cloud Chrome.

This is NOT UI Automation or real browser automation, and cannot authorize input.
See LIVE-BROWSER-COMPONENT-EVIDENCE.md for actual public browser steps and results.
Run from the repository root: python -m qa.live_browser_boundary_replay
"""
from dataclasses import replace
import time

from skydive_assist import public_browser as browser
from skydive_assist.desktop_broker import DesktopFrame, DesktopIdentity

SEARCH_URL = "https://www.google.com/search?q=beginner+networking+course"
QUERY = "beginner networking course"
# Tracking identifier on the Udemy href is redacted; query remains disallowed.
OBSERVED_LINKS = (
    ("https://www.netacad.com/courses/networking-basics?courseLang=en-US", False),
    ("https://www.coursera.org/courses?query=networking&productDifficultyLevel=Beginner", False),
    ("https://learn.microsoft.com/en-us/training/modules/network-fundamentals/", True),
    ("https://www.cisco.com/site/us/en/learn/training-certifications/training/netacad/index.html", True),
    ("https://www.freecodecamp.org/news/free-computer-networking-course/", True),
    ("https://www.netacad.com/networking", True),
    ("https://www.udemy.com/course/introduction-to-networking-for-complete-beginners/?srsltid=REDACTED", False),
    ("https://www.futureskillsprime.in/course/networking-basics/", True),
)
SOURCE = OBSERVED_LINKS[2][0]
TARGET = SOURCE + "1-introduction"


def main():
    assert browser._public_query(QUERY)
    assert browser._rank_source(SEARCH_URL, QUERY)
    for link, allowed in OBSERVED_LINKS:
        assert browser._public_link_url(link) is allowed, link
    print("Captured search URL accepted; destination policy 8/8 (5 allowed, 3 denied).")
    # Explicitly synthetic metadata: the URL and title were observed in a real
    # browser, but a native trusted observation cannot be made on this Linux host.
    now = time.monotonic()
    identity = DesktopIdentity("chrome", 1, 1, 1, "synthetic", "offline-replay")
    frame = DesktopFrame(identity, "offline-replay", now, "synthetic", b"",
                         1200, 800, settled=True, verified_url=SOURCE)
    links = (browser.BrowserLink("intro-replay", "Introduction", TARGET,
                                 (1, 1, 9, 9), True),)
    observed = browser.BrowserObservation(frame, links)
    assert browser.is_unique_safe_visible_title(
        observed, ("learn.microsoft.com",), "Introduction", now=now)
    assert not browser.is_unique_safe_visible_title(
        observed, ("www.google.com",), "Introduction", now=now)
    assert not browser.is_unique_safe_visible_title(
        observed, ("learn.microsoft.com",), "Introduction", now=now + 11)
    assert not browser.is_unique_safe_visible_title(
        replace(observed, links=links + links), ("learn.microsoft.com",),
        "Introduction", now=now)
    print("Captured title policy 4/4 (synthetic observation metadata).")


if __name__ == "__main__":
    main()
