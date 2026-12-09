"""The performance engine: an engraved score -> the engine's NoteEvents, with a musical interpretation.

    from perform.score import Score                  # what the page says: exact quarter notes, marks, spanners
    from perform import settings
    from perform.interpret import interpret          # Score + settings -> Performance (events, rows, report)
    from perform.piece import write_units            # a piece's score step: every unit of a piece folder

See README.md. Importers live in perform.importers (LilyPond today).
"""
