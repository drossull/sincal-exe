;;; =========================================================================
;;; COMANDO: SINCAL-ESCALAS
;;; Crea escalas de dibujo estandarizadas para planos trabajados en METROS
;;; =========================================================================
(defun c:SINCAL-ESCALAS (/ *error* SINCAL:CrearEscala SINCAL:ExisteEscala listaEscalas old-cmdecho esc)
  (vl-load-com)
  (setq old-cmdecho (getvar "CMDECHO"))
  (defun *error* (message)
    (setvar "CMDECHO" old-cmdecho)
    (if message (princ (strcat "\nSINCAL-ESCALAS: " message)))
    (princ))
  (setvar "CMDECHO" 0)

  (defun SINCAL:ExisteEscala (nombre / item data found)
    (foreach item (dictsearch (namedobjdict) "ACAD_SCALELIST")
      (if (= (car item) 350)
        (progn
          (setq data (entget (cdr item)))
          (if (= (strcase (cdr (assoc 300 data))) (strcase nombre)) (setq found T)))))
    found)

  (defun SINCAL:CrearEscala (nombre proporcion / dict key index pos en result)
    ;; SCALELISTEDIT puede recrear otros registros sin uso incluso con Add.
    ;; Anadir solo el registro ausente, sin reconstruir la lista del dibujo.
    (if (not (SINCAL:ExisteEscala nombre))
      (progn
        (setq dict (cdr (assoc -1 (dictsearch (namedobjdict) "ACAD_SCALELIST"))))
        (if (not dict)
          (setq dict (dictadd (namedobjdict) "ACAD_SCALELIST"
            (entmakex '((0 . "DICTIONARY") (100 . "AcDbDictionary") (280 . 0) (281 . 1))))))
        (setq index 0 key "SINCAL_SCALE_0" pos (vl-string-search ":" proporcion))
        (while (dictsearch dict key)
          (setq index (1+ index) key (strcat "SINCAL_SCALE_" (itoa index))))
        (setq en (entmakex (list '(0 . "SCALE") '(100 . "AcDbScale") '(70 . 0)
          (cons 300 nombre) (cons 140 (atof (substr proporcion 1 pos)))
          (cons 141 (atof (substr proporcion (+ pos 2)))) '(290 . 0))))
        (if en (setq result (vl-catch-all-apply 'dictadd (list dict key en))))
        (if (or (not en) (vl-catch-all-error-p result) (not result))
          (progn
            ;; Solo deshacer nuestra creacion fallida, nunca un registro previo.
            (if en (entdel en))
            (princ (strcat "\n[SINCAL] No se pudo crear la escala " nombre ".")))))))

  ;; Proporcion Papel:Dibujo para un modelo trabajado en metros.
  (setq listaEscalas
    '(
      ("1:5 (m)"   . "1000:5")
      ("1:10 (m)"  . "1000:10")
      ("1:20 (m)"  . "1000:20")
      ("1:25 (m)"  . "1000:25")
      ("1:50 (m)"  . "1000:50")
      ("1:75 (m)"  . "1000:75")
      ("1:100 (m)" . "1000:100")
      ("1:200 (m)" . "1000:200")
      ("1:250 (m)" . "1000:250")
      ("1:500 (m)" . "1000:500")
      ("1:1000 (m)". "1000:1000")
    )
  )

  (princ "\n--- GENERANDO ESCALAS SINCAL (METROS) ---")
  
  ;; Bucle de inyección
  (foreach esc listaEscalas
    (SINCAL:CrearEscala (car esc) (cdr esc))
    (princ (strcat "\n[+] Escala disponible: " (car esc)))
  )

  (setvar "CMDECHO" old-cmdecho)
  (princ "\n[SINCAL] Escalas disponibles; las existentes no se modificaron. Ya puedes asignarlas en tus Viewports.")
  (princ)
)

;;; FIN DEL CODIGO