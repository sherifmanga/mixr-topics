# Mixr forum topic index

Public index page of all topics on https://mixr.yoo7.com, served by GitHub Pages. To refresh it after new topics are published, run `python3 build.py` (Python 3, no packages). Safe to run repeatedly: it only rewrites the file when the topic list changed. It reads the forum's section pages, rewrites `index.html` with every topic grouped by section, and prints the topic count. Commit and push `index.html`; never edit the HTML by hand.
