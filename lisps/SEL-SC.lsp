;;; SEL-SC: conserva una escala EXISTENTE; nunca agrega ni recrea representaciones.
;;; AutoCAD / ZWCAD Windows. Los contextos se leen; solo -OBJECTSCALE los modifica.
(vl-load-com)

(defun DEA:Contextos (ent / data ext manager dict item first scale result)
  (if (and (setq data (entget ent)) (setq ext (cdr (assoc 360 data)))
           (setq manager (dictsearch ext "AcDbContextDataManager"))
           (setq dict (dictsearch (cdr (assoc -1 manager)) "ACDB_ANNOTATIONSCALES")))
    (progn
      (setq dict (cdr (assoc -1 dict)) first T)
      (while (setq item (dictnext dict first))
        (setq first nil)
        (if (and (assoc 340 item) (setq scale (entget (cdr (assoc 340 item)))))
          (setq result (cons (cons (cdr (assoc 300 scale)) item) result))))))
  (reverse result))

(defun DEA:EscalasDeObjeto (ent) (mapcar 'car (DEA:Contextos ent)))

(defun DEA:Unicos (lista / resultado elemento)
  (foreach elemento lista
    (if (not (member elemento resultado)) (setq resultado (cons elemento resultado))))
  (reverse resultado))

(defun DEA:Registros (ss / i en scales result)
  (setq i 0)
  (if ss (repeat (sslength ss)
    (setq en (ssname ss i) i (1+ i) scales (DEA:EscalasDeObjeto en))
    (if scales (setq result (cons (cons en scales) result)))))
  (reverse result))

(defun DEA:ElegirEscala (escalas / indice opcion cancelado escala)
  (princ "\nEscalas existentes en los objetos con varias representaciones:")
  (setq indice 1)
  (foreach escala escalas
    (princ (strcat "\n  " (itoa indice) ". " escala)) (setq indice (1+ indice)))
  (while (and (not cancelado) (or (null opcion) (< opcion 1) (> opcion (length escalas))))
    (setq opcion (getint (strcat "\nNumero de la escala a conservar [1-"
      (itoa (length escalas)) "] <Cancelar>: ")))
    (if (null opcion) (setq cancelado T)))
  ;; PRINC devuelve su texto, que NO es nil: Enter debe devolver nil explicitamente.
  (if cancelado (progn (princ "\nOperacion cancelada; no se modificaron objetos.") nil)
    (nth (1- opcion) escalas)))

(defun DEA:Fail (message) (setq DEA:reason message) (exit))

(defun DEA:Estado (en)
  (list (entget en '("*")) (DEA:Contextos en)))

(defun DEA:Geometria (en escala / context data)
  (setq context (cdr (assoc escala (DEA:Contextos en))) data (entget en))
  ;; El indicador de contexto predeterminado puede cambiar al eliminar otro.
  ;; Verificar su geometria, no esos indicadores administrativos.
  (list
    (vl-remove-if-not '(lambda (p) (or (<= 10 (car p) 59)
      (<= 110 (car p) 149) (<= 210 (car p) 239))) context)
    (if (= (cdr (assoc 0 data)) "DIMENSION")
      (vl-remove-if-not '(lambda (p) (member (car p) '(1 13 14 15 16 42 50 51 52 53 210))) data))))

(defun DEA:BorrarEscala (en escala)
  (command-s "_.-OBJECTSCALE" (ssadd en) "" "_Delete" escala ""))

(defun DEA:MismasEscalas (a b)
  (and (= (length a) (length b)) (vl-every '(lambda (s) (member s b)) a)))

(defun DEA:BaseMLeaderValida (en / contexts)
  ;; Una unica representacion sin base se observo duplicando MOVE en AutoCAD.
  ;; La geometria puede ser identica: verificar tambien el indicador de base.
  ;; Solo lectura; nunca parchear estos diccionarios mediante ENTMOD.
  (or (/= (cdr (assoc 0 (entget en))) "MULTILEADER")
      (and (setq contexts (DEA:Contextos en))
           (= (length contexts) 1)
           (equal (cdr (assoc 290 (cdar contexts))) 1))))

(defun DEA:Limpiar (registros conservar / DEA:reason result pendientes record en scales
    data espacio omitidos snapshots snapshot echo begun changed esperado escala geometry)
  (setq omitidos 0 espacio (if (= (getvar "CVPORT") 1) (getvar "CTAB") "Model"))
  (setq result (vl-catch-all-apply
    '(lambda ()
      (foreach record registros
        (setq en (car record) scales (DEA:EscalasDeObjeto en) data (entget en))
        (if (and conservar (> (length scales) 1) (member conservar scales)
                 (= (cdr (assoc 410 data)) espacio)
                 (= 0 (logand 4 (cdr (assoc 70 (tblsearch "LAYER" (cdr (assoc 8 data))))))))
          (progn
            (setq pendientes (cons (cons en scales) pendientes)
                  snapshots (cons (cons en (DEA:Estado en)) snapshots)))
          (setq omitidos (1+ omitidos))))
      (if pendientes
        (progn
          ;; No cerrar un grupo UNDO ajeno ni trabajar sin posibilidad de revertir.
          (if (or (/= 1 (logand 3 (getvar "UNDOCTL"))) (/= 0 (logand 8 (getvar "UNDOCTL"))))
            (DEA:Fail "Se necesita UNDO habilitado en modo completo y sin otro grupo abierto."))
          (setq echo (getvar "CMDECHO")) (setvar "CMDECHO" 0)
          (command-s "_.UNDO" "_Begin") (setq begun T)
          (foreach record (reverse pendientes)
            (setq en (car record) esperado (cdr record) geometry (DEA:Geometria en conservar))
            (foreach escala (cdr record)
              (if (/= escala conservar)
                (progn
                  ;; Comprobar que la representacion elegida sigue existiendo ANTES de borrar.
                  (if (not (DEA:MismasEscalas esperado (DEA:EscalasDeObjeto en)))
                    (DEA:Fail "Las escalas cambiaron durante la operacion."))
                  (DEA:BorrarEscala en escala)
                  (setq esperado (vl-remove escala esperado))
                  (if (not (and (DEA:MismasEscalas esperado (DEA:EscalasDeObjeto en))
                                (equal geometry (DEA:Geometria en conservar) 1e-8)))
                    (DEA:Fail "CAD no conservo las escalas o la geometria esperadas.")))))
            (if (not (equal (DEA:EscalasDeObjeto en) (list conservar)))
              (DEA:Fail "No se pudo verificar la escala conservada."))
            (if (not (DEA:BaseMLeaderValida en))
              (DEA:Fail "MLEADER sin representacion predeterminada valida; se revierte la limpieza.")))
          (command-s "_.UNDO" "_End") (setq begun nil)))
      (list T (length pendientes) omitidos)) nil))
  (if begun
    (progn
      ;; Un comando rechazado puede no haber cambiado nada: no deshacer la accion
      ;; anterior del usuario si este grupo esta vacio.
      (setq changed (vl-some '(lambda (s) (not (equal (cdr s) (DEA:Estado (car s))))) snapshots))
      (command-s "_.UNDO" "_End") (setq begun nil)
      (if changed (command-s "_.U"))
      (if (not (vl-every '(lambda (s) (equal (cdr s) (DEA:Estado (car s)))) snapshots))
        (setq DEA:reason "No se pudo verificar la reversion. Revise las cotas antes de guardar."))))
  (if echo (setvar "CMDECHO" echo))
  (if (vl-catch-all-error-p result)
    (list nil (cond (DEA:reason) ((vl-catch-all-error-message result)))) result))

(defun c:SEL-SC (/ *error* seleccion registros multiples todas conservar result record)
  (defun *error* (mensaje)
    (if (and mensaje (not (wcmatch (strcase mensaje) "*CANCEL*,*QUIT*,*EXIT*,*BREAK*")))
      (princ (strcat "\nSEL-SC: " mensaje))) (princ))
  (setq seleccion (ssget "_I"))
  (if (null seleccion)
    (progn (princ "\nSeleccione objetos anotativos: ") (setq seleccion (ssget))))
  (setq registros (DEA:Registros seleccion)
        multiples (vl-remove-if-not '(lambda (r) (> (length (cdr r)) 1)) registros))
  (cond
    ((null seleccion) (princ "\nNo se seleccionaron objetos."))
    ((null multiples) (princ "\nNo hay escalas sobrantes. No se modifico ningun objeto."))
    (T
      (foreach record multiples (setq todas (append (cdr record) todas)))
      (setq todas (vl-sort (DEA:Unicos todas) '(lambda (a b) (< (strcase a) (strcase b)))))
      (princ "\nSolo se limpiaran objetos que YA tengan la escala elegida; los demas quedan intactos.")
      (if (setq conservar (DEA:ElegirEscala todas))
        (progn
          (setq result (DEA:Limpiar registros conservar))
          (if (car result)
            (princ (strcat "\nSEL-SC: " (itoa (cadr result)) " objeto(s) verificados con " conservar
              ". Sin cambios: " (itoa (- (sslength seleccion) (cadr result))) "."))
            (princ (strcat "\nSEL-SC: operacion no completada. " (cadr result))))))))
  (princ))
(princ)
