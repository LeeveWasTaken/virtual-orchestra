%% vo-listener.ly: the event log of the LilyPond importer (music/perform/importers/lilypond.py; LilyPond 2.24).
%% From spike S2 (the LilyPond prototype on Beethoven 5/I and II); the Scheme names keep their s2- prefix.
%%
%% Extends the idea of LilyPond's own ly/event-listener.ly (which is also compiled once, for comparison)
%% with what a performance engine needs and event-listener.ly does not give:
%%   * exact moments and durations as rationals of a whole note ("3/8", never 0.375000),
%%   * one file per compile with a stable voice id and the staff id on every line (event-listener.ly writes one
%%     file per staff *instrumentName* and merges voices; staves without a string name collide),
%%   * written AND sounding pitch (\transposition = Staff.instrumentTransposition), with spelling,
%%   * tempo / metronome marks, rehearsal marks, key and time signatures, the bar map (bar number,
%%     measurePosition, timing on/off for cadenzas) on every timestep,
%%   * tremolo, multi-measure rests, trill spans, text spans, plus a catch-all for any event class not handled,
%%   * LilyPond's OWN resolution of ties, slurs, hairpins and line spanners: the grobs' bounds are read at the end of
%%     translation and mapped back to the note events that caused them (no re-implementation of tie rules).
%%
%% Output: <output-name>.events.tsv, tab separated, one record per line, first field the record kind.
%%   voice   vid  staff-id  voice-id  moment-created  instrumentName  transposition
%%   note    moment  vid  nid  written  sounding  dur-string  dur-length  origin  in-chord-articulations
%%   rest    moment  vid  eid  dur-string  dur-length  kind(rest|mmrest)
%%   ev      moment  vid  eid  class  value...          (articulations, dynamics, text, spanner events, ...)
%%   tick    moment  bar  measurePosition  measureLength  timeSig  timing
%%   global  moment  class  value...                     (tempo, marks, heard at Score level)
%%   grob    name  cause-eid  left-moment  right-moment  left-note-ids  right-note-ids  live  text
%%   meta    key  value                                  (written by the driver: unfolded 0/1)
%%   volta   part  start  length                         (written by the driver: each part's \repeat volta)
%%   other   moment  vid  class                          (an event class nobody handles: must stay empty)
%% A pitch is octave:notename:alteration:midi, octave 0 = the octave of middle C (c'), notename 0..6 = c..b,
%% alteration in whole tones as a rational (-1/2 = flat), midi = 60 + semitones.
%% A moment is main or main|grace, both rationals of a whole note.

\version "2.24.0"

#(define s2-out-file (string-append (ly:parser-output-name) ".events.tsv"))
#(define s2-port #f)
% s2-ids: stream-event -> id string
#(define s2-ids (make-hash-table 4096))
#(define s2-next-id 0)
#(define s2-next-voice 0)
#(define s2-grobs '())
#(define s2-grob-seen (make-hash-table 1024))

#(define (s2-clean s)
   (let ((str (if (string? s) s (ly:format "~a" s))))
     (list->string (map (lambda (c) (if (memv c '(#\tab #\newline #\return)) #\space c))
                        (string->list str)))))

#(define (s2-write . fields)
   (if (not s2-port)
       (begin
         (set! s2-port (open-file s2-out-file "wb"))   ; binary: LF line ends on every platform
         (set-port-encoding! s2-port "UTF-8")))  ; else Windows writes text marks ("più") in the locale
   (display (string-join (map s2-clean fields) "\t") s2-port)
   (newline s2-port))

#(define (s2-rat m-num m-den) (number->string (/ m-num m-den)))

#(define (s2-mom m)
   (let ((main (/ (ly:moment-main-numerator m) (ly:moment-main-denominator m)))
         (grace (/ (ly:moment-grace-numerator m) (ly:moment-grace-denominator m))))
     (if (zero? grace)
         (number->string main)
         (string-append (number->string main) "|" (number->string grace)))))

#(define (s2-len dur) (s2-mom (ly:duration-length dur)))

#(define (s2-pitch p)
   (if (ly:pitch? p)
       (string-append (number->string (ly:pitch-octave p)) ":"
                      (number->string (ly:pitch-notename p)) ":"
                      (number->string (ly:pitch-alteration p)) ":"
                      (number->string (+ 60 (ly:pitch-semitones p))))
       "-"))

#(define (s2-text t)
   (cond ((string? t) t)
         ((markup? t) (markup->string t))
         ((null? t) "")
         (else (ly:format "~a" t))))

#(define (s2-id! ev prefix)
   (let ((old (hashq-ref s2-ids ev #f)))
     (or old
         (begin
           (set! s2-next-id (1+ s2-next-id))
           (let ((id (string-append prefix (number->string s2-next-id))))
             (hashq-set! s2-ids ev id)
             id)))))

#(define (s2-origin ev)
   (let ((o (ly:event-property ev 'origin)))
     (if (ly:input-location? o)
         (let ((l (ly:input-file-line-char-column o)))
           (ly:format "~a:~a:~a" (car l) (cadr l) (cadddr l)))
         "")))

#(define (s2-class ev) (car (ly:event-property ev 'class)))

#(define (s2-art-summary arts)
   ;; articulations stored inside a note event (notes inside a chord): class=type
   (string-join
    (map (lambda (a)
           (let ((get (lambda (sym) (if (ly:stream-event? a)
                                        (ly:event-property a sym #f)
                                        (ly:music-property a sym #f)))))
             (ly:format "~a=~a"
                        (if (ly:stream-event? a) (s2-class a) (ly:music-property a 'name))
                        (cond ((get 'articulation-type) => identity)
                              ((get 'tremolo-type) => identity)
                              ((get 'span-direction) => identity)
                              (else "")))))
         arts)
    ","))

%% Classes that the voice engraver logs explicitly (the catch-all ignores them).
#(define s2-handled
   '(note-event rest-event multi-measure-rest-event skip-event articulation-event tremolo-event
     text-script-event absolute-dynamic-event crescendo-event decrescendo-event slur-event
     phrasing-slur-event tie-event trill-span-event text-span-event breathing-event glissando-event
     tempo-change-event beam-event key-change-event tuplet-span-event time-signature-event mark-event rehearsal-mark-event
     ad-hoc-mark-event multi-measure-text-event multi-measure-articulation-event
     bar-event volta-repeat-start-event volta-repeat-end-event break-event page-break-event
     line-break-event page-turn-event label-event))

#(define (s2-voice-engraver context)
   (let ((vid #f))
     (define (now) (s2-mom (ly:context-current-moment context)))
     (define (ev-line ev . values)
       (apply s2-write "ev" (now) vid (s2-id! ev "e") (symbol->string (s2-class ev)) values))
     (make-engraver
      ((initialize engraver)
       (set! s2-next-voice (1+ s2-next-voice))
       (set! vid (string-append "v" (number->string s2-next-voice)))
       (let ((staff (ly:context-find context 'Staff)))
         (s2-write "voice" vid
                   (if staff (ly:context-id staff) "")
                   (ly:context-id context)
                   (now)
                   (s2-text (ly:context-property context 'instrumentName ""))
                   (s2-pitch (ly:context-property context 'instrumentTransposition #f)))))
      (listeners
       ((note-event engraver ev)
        (let* ((p (ly:event-property ev 'pitch))
               (tr (ly:context-property context 'instrumentTransposition #f))
               (sounding (if (and (ly:pitch? p) (ly:pitch? tr)) (ly:pitch-transpose p tr) p))
               (dur (ly:event-property ev 'duration)))
          (s2-write "note" (now) vid (s2-id! ev "n")
                    (s2-pitch p) (s2-pitch sounding)
                    (ly:duration->string dur) (s2-len dur)
                    (s2-origin ev)
                    (s2-art-summary (ly:event-property ev 'articulations '())))))
       ((rest-event engraver ev)
        (let ((dur (ly:event-property ev 'duration)))
          (s2-write "rest" (now) vid (s2-id! ev "e") (ly:duration->string dur) (s2-len dur) "rest")))
       ((multi-measure-rest-event engraver ev)
        (let ((dur (ly:event-property ev 'duration)))
          (s2-write "rest" (now) vid (s2-id! ev "e") (ly:duration->string dur) (s2-len dur) "mmrest")))
       ((articulation-event engraver ev)
        (ev-line ev (ly:event-property ev 'articulation-type "") (ly:event-property ev 'direction 0)))
       ((multi-measure-articulation-event engraver ev)
        (ev-line ev (ly:event-property ev 'articulation-type "") (ly:event-property ev 'direction 0)))
       ((tremolo-event engraver ev)
        (ev-line ev (ly:event-property ev 'tremolo-type 0)))
       ((text-script-event engraver ev)
        (ev-line ev (s2-text (ly:event-property ev 'text "")) (ly:event-property ev 'direction 0)))
       ((multi-measure-text-event engraver ev)
        (ev-line ev (s2-text (ly:event-property ev 'text "")) (ly:event-property ev 'direction 0)))
       ((absolute-dynamic-event engraver ev)
        (ev-line ev (s2-text (ly:event-property ev 'text ""))))
       ((crescendo-event engraver ev)
        (ev-line ev (ly:event-property ev 'span-direction 0) (ly:event-property ev 'span-type "")
                 (s2-text (ly:event-property ev 'span-text ""))))
       ((decrescendo-event engraver ev)
        (ev-line ev (ly:event-property ev 'span-direction 0) (ly:event-property ev 'span-type "")
                 (s2-text (ly:event-property ev 'span-text ""))))
       ((slur-event engraver ev)
        (ev-line ev (ly:event-property ev 'span-direction 0)))
       ((phrasing-slur-event engraver ev)
        (ev-line ev (ly:event-property ev 'span-direction 0)))
       ((trill-span-event engraver ev)
        (ev-line ev (ly:event-property ev 'span-direction 0)))
       ((text-span-event engraver ev)
        (ev-line ev (ly:event-property ev 'span-direction 0)))
       ((tuplet-span-event engraver ev)
        ;; the bracket only: tuplet durations are already exact in each note's duration (e.g. 16*2/3 = 1/24)
        (ev-line ev (ly:event-property ev 'span-direction 0)
                 (ly:format "~a/~a" (ly:event-property ev 'numerator 1) (ly:event-property ev 'denominator 1))))
       ((tie-event engraver ev) (ev-line ev))
       ((breathing-event engraver ev) (ev-line ev))
       ((glissando-event engraver ev) (ev-line ev))
       ((key-change-event engraver ev)
        (ev-line ev (s2-pitch (ly:event-property ev 'tonic #f))
                 (string-join (map (lambda (pr) (ly:format "~a:~a" (car pr) (cdr pr)))
                                   (ly:event-property ev 'pitch-alist '())) ",")))
       ((music-event engraver ev)
        (let ((cls (s2-class ev)))
          (if (not (memq cls s2-handled))
              (s2-write "other" (now) vid (symbol->string cls)))))))))

#(define (s2-bound-notes g)
   ;; note ids behind a spanner bound: a NoteHead directly, or the heads of a NoteColumn
   (let ((heads (cond ((not (ly:grob? g)) '())
                      ((grob::has-interface g 'note-head-interface) (list g))
                      ((grob::has-interface g 'note-column-interface)
                       (let ((arr (ly:grob-object g 'note-heads #f)))
                         (if (ly:grob-array? arr) (ly:grob-array->list arr) '())))
                      (else '()))))
     (string-join
      (filter string?
              (map (lambda (h) (let ((c (event-cause h))) (and c (hashq-ref s2-ids c #f)))) heads))
      ",")))

#(define (s2-bound-when g)
   (if (ly:grob? g)
       (let ((col (ly:item-get-column g)))
         (if (ly:grob? col) (s2-mom (ly:grob-property col 'when)) "?"))
       "?"))

#(define (s2-score-engraver context)
   (let ((last-tick #f))
     (define (now) (s2-mom (ly:context-current-moment context)))
     (define (remember! grob)
       (if (not (hashq-ref s2-grob-seen grob #f))
           (begin (hashq-set! s2-grob-seen grob #t)
                  (set! s2-grobs (cons grob s2-grobs)))))
     (make-engraver
      (listeners
       ((tempo-change-event engraver ev)
        (let ((unit (ly:event-property ev 'tempo-unit #f))
              (count (ly:event-property ev 'metronome-count #f)))
          (s2-write "global" (now) "tempo"
                    (if (ly:duration? unit) (s2-len unit) "")
                    (if count count "")
                    (s2-text (ly:event-property ev 'text "")))))
       ((mark-event engraver ev)
        (s2-write "global" (now) (symbol->string (s2-class ev))
                  (s2-text (ly:event-property ev 'label ""))
                  (ly:context-property context 'rehearsalMark "")))
       ((time-signature-event engraver ev)
        (s2-write "global" (now) "time-signature-event"
                  (ly:event-property ev 'numerator "") (ly:event-property ev 'denominator ""))))
      ((process-music engraver)
       (let* ((bar (ly:context-property context 'currentBarNumber 0))
              (pos (ly:context-property context 'measurePosition #f))
              (len (ly:context-property context 'measureLength #f))
              (ts (ly:context-property context 'timeSignatureFraction #f))
              (timing (ly:context-property context 'timing #f))
              (rec (list (now) (number->string bar)
                         (if (ly:moment? pos) (s2-mom pos) "?")
                         (if (ly:moment? len) (s2-mom len) "?")
                         (if (pair? ts) (ly:format "~a/~a" (car ts) (cdr ts)) "?")
                         (if timing "1" "0"))))
         (if (not (equal? rec last-tick))
             (begin (set! last-tick rec) (apply s2-write "tick" rec)))))
      (acknowledgers
       ((tie-interface engraver grob source) (remember! grob))
       ((slur-interface engraver grob source) (remember! grob))
       ((hairpin-interface engraver grob source) (remember! grob))
       ((line-spanner-interface engraver grob source) (remember! grob)))
      ((finalize engraver)
       (for-each
        (lambda (g)
          (let* ((cause (event-cause g))
                 (left (ly:spanner-bound g LEFT))
                 (right (ly:spanner-bound g RIGHT)))
            (s2-write "grob" (symbol->string (grob::name g))
                      (if cause (or (hashq-ref s2-ids cause #f) (symbol->string (s2-class cause))) "")
                      (s2-bound-when left) (s2-bound-when right)
                      (s2-bound-notes left) (s2-bound-notes right)
                      (if (grob::is-live? g) "1" "0")
                      (if (grob::has-interface g 'dynamic-text-spanner-interface)
                          (s2-text (ly:grob-property g 'text ""))
                          ""))))
        (reverse s2-grobs))
       (if s2-port (begin (close-port s2-port) (set! s2-port #f)))))))

\layout {
  \context {
    \Voice
    \consists #s2-voice-engraver
  }
  \context {
    \Score
    \consists #s2-score-engraver
  }
}
