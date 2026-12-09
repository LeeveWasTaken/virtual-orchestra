%% mini.ly: the performance engine's test score. Twelve bars that hold one of everything the interpreter reads.
%% Compiled once with LilyPond 2.24.4 into mini.events.tsv and mini.midi (both committed), so the tests need no
%% LilyPond; with LilyPond present test_perform.py recompiles it and checks the log is byte-identical.
%%
%%   lilypond -I music/perform/importers/ly -dno-print-pages -dmidi-extension=midi -o OUT/mini mini.ly

\version "2.24.0"
\include "vo-unfold.ly"
\include "vo-listener.ly"

clar = \relative c'' {                 % two clarinets in B flat on one staff, written pitch
  \key d \minor \time 3/4
  \repeat volta 2 {
    d4\p( e f) |                       % 1  a slur; one line outside a voice split = a2
    <d f>2.\< |                        % 2  a chord = one note each; a hairpin on a held note
    <e g>4\f r r |                     % 3
  }
  << { a4\sf g f } \\ { f4 e d } >> |  % 4  the two players as two voices; sf
  d2.\trill\fermata |                  % 5  a trill under a fermata
  \acciaccatura { e16 } d4-. d-> d-- | % 6  grace note; staccato, accent, tenuto
  d2.:8 |                              % 7  stem tremolo, eighth strokes
  d4\fp ~ d2 |                         % 8  fp on a tied note
  d2.\pp |                             % 9
  \bar "|."
}

cello = \relative c {
  \clef bass \key c \minor \time 3/4
  \repeat volta 2 {
    c4\p^"pizz." d ees |               % 1  pizzicato
    c2.^"arco"\cresc |                 % 2  arco; cresc. with dashes
    d4\f\! r r |                       % 3
  }
  <g, d' b' g'>4\ff r r |              % 4  a four-note chord: more than the section sounds at once
  c2.\fermata |                        % 5  the fermata, here on a plain note
  c8\p\< d ees f g aes |               % 6  a hairpin over a run
  b4\f^"rit." c d |                    % 7  ritardando
  c2.:32^"a tempo" |                   % 8  stem tremolo, thirty-second strokes
  c2.\pp |                             % 9
  \bar "|."
}

#(for-each (lambda (r) (apply s2-write "volta" r)) (s2-volta-report '(clar cello)))
#(s2-write "meta" "unfolded" "1")

\score {
  \unfoldRepeats
  <<
    \new Staff = "one" { \transposition bes \tempo "Andante" 4 = 60 \clar }
    \new Staff = "two" { \cello }
  >>
  \layout { }
  \midi { }
}
