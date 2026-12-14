# Only News

A comment-free news page. Every hour, GitHub Actions runs `build.py`, which reads the feeds in `feeds.txt`, removes opinion pieces and fluff, groups the same story across outlets, ranks stories by how widely they're covered, and publishes `site/index.html` to GitHub Pages.

Edit `feeds.txt` to change sources (format: `Topic | feed address`).
