%% vo-unfold.ly: helpers for the importer's drivers (LilyPond 2.24); from spike S2.
%%
%% Mutopia's Beethoven 5/I keeps rehearsal marks, the tempo text and the cadenza's \cadenzaOn in a separate
%% "struktur" voice that has NO \repeat: only the instrument parts carry \repeat volta 2 { exposition }.
%% Under \unfoldRepeats the parts get twice the exposition but struktur would not, so every mark after the
%% exposition, and struktur's own \cadenzaOn/\cadenzaOff (which switch Score timing), would land 124 bars early.
%% s2-unfold-like repeats struktur's leading elements over exactly the parts' volta body, and resets the
%% rehearsal mark counter for the second pass so the letters A..F come out again.

\version "2.24.0"

#(define (s2-mom=? a b) (not (or (ly:moment<? a b) (ly:moment<? b a))))

#(define (s2-first-volta music)
   ;; (start-moment . body-length) of the first \repeat volta in a sequential music, at top level.
   ;; A wrapper around the sequence (\relative c' { ... }) is looked through.
   (let ((inner (ly:music-property music 'element #f)))
     (if (and (null? (ly:music-property music 'elements '())) (ly:music? inner))
         (s2-first-volta inner)
         (let loop ((els (ly:music-property music 'elements '())) (t (ly:make-moment 0)))
           (cond ((null? els) #f)
                 ((eq? (ly:music-property (car els) 'name) 'VoltaRepeatedMusic)
                  (let ((alts (ly:music-property (car els) 'elements '())))
                    (if (pair? alts) (ly:error "s2: \\repeat volta with alternatives is not handled"))
                    (cons t (ly:music-length (ly:music-property (car els) 'element)))))
                 (else (loop (cdr els) (ly:moment-add t (ly:music-length (car els))))))))))

#(define (s2-volta-report syms)
   ;; one "volta" record per part variable: name, start, body length (all rationals of a whole note)
   (map (lambda (sym)
          (let* ((m (ly:parser-lookup sym))
                 (v (and (ly:music? m) (s2-first-volta m))))
            (list (symbol->string sym)
                  (if v (number->string (/ (ly:moment-main-numerator (car v)) (ly:moment-main-denominator (car v)))) "-")
                  (if v (number->string (/ (ly:moment-main-numerator (cdr v)) (ly:moment-main-denominator (cdr v)))) "-"))))
        syms))

#(define (s2-unfold-like struktur volta)
   ;; struktur with its elements in [0, start+len) played, then [start, start+len) again, then the rest.
   ;; Only start = 0 is needed here; the split must fall on an element boundary.
   (let ((start (car volta)) (len (cdr volta)))
     (if (not (s2-mom=? start (ly:make-moment 0)))
         (ly:error "s2: only a repeat from the beginning is handled"))
     (let loop ((els (ly:music-property struktur 'elements)) (t (ly:make-moment 0)) (acc '()))
       (cond ((s2-mom=? t len)
              (make-sequential-music
               (append (map ly:music-deep-copy (reverse acc))
                       (list (context-spec-music (make-property-set 'rehearsalMark 1) 'Score))
                       (list struktur))))
             ((null? els) (ly:error "s2: struktur is shorter than the repeat"))
             ((ly:moment<? len t) (ly:error "s2: the repeat ends inside a struktur element"))
             (else (loop (cdr els) (ly:moment-add t (ly:music-length (car els))) (cons (car els) acc)))))))
