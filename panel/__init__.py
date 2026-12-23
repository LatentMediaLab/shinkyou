"""
The panel on which the Entity writes, in a brush hand: Japanese in columns, as an
oracle is written, latin across. It is slow — every screen a full repaint of some
ten seconds — so it bears one utterance at a time and never anything else.

  page.py     its size, colours, margins and fonts
  phrases.py  the marks in a screen's words: where a line may part, the aside, the note
  across.py   words written across, line by line
  columns.py  Japanese written in columns (縦書き)
  drawing.py  whether words will stand, and drawing them to an image
  display.py  the panel itself (or screen.png), each screen drawn in the background
"""
