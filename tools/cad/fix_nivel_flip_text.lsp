;;; Author only on a disposable master copy, then run the native regression.
;;; MiddleCenter flips use cached field widths; Middle reflects the geometric
;;; center directly and keeps the existing single-line field tree intact.
(vl-load-com)
(defun SNF:Author (/ name selection level point)
  (foreach name '("NIVEL" "NIVEL_MM")
    (command-s "_.BEDIT" name)
    (setq selection (ssget "_X" '((0 . "ATTDEF") (2 . "NIVEL"))))
    (if (or (not selection) (/= 1 (sslength selection)))
      (progn (princ "Expected exactly one NIVEL attribute; abort without saving.") (exit)))
    (setq level (vlax-ename->vla-object (ssname selection 0))
          point (vla-get-TextAlignmentPoint level))
    (vla-put-Alignment level 4) ; acAlignmentMiddle
    (vla-put-TextAlignmentPoint level point)
    (command-s "_.BCLOSE" "_Save")
    (command-s "_.ATTSYNC" "_Name" name))
  (princ))
