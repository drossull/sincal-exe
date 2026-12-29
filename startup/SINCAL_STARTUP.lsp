;;; =========================================================================
;;; SINCAL_STARTUP.lsp
;;; Archivo maestro de inicialización SINCAL
;;; (Variables, Propiedades, Escalas y Atajos de Color)
;;; =========================================================================
(vl-load-com)

;; El pinzamiento necesita la DLL del editor tambien con loaders anteriores.
(if (not (member "SRG:LOAD" (atoms-family 1)))
  (progn
    (setq sincal-revision-editor-file
      (findfile (strcat (getenv "APPDATA") "/Estandar SINCAL/lisps/REV-EDIT.lsp")))
    (if sincal-revision-editor-file
      (vl-catch-all-apply 'load (list sincal-revision-editor-file)))))

;; Compatibility with installed versions whose old acaddoc list omits PNDMAKE.
;; This startup is itself an updateable resource and is already in that list.
(if (not (member "C:PNDMAKE" (atoms-family 1)))
  (progn
    (setq sincal-pndmake-file
      (findfile (strcat (getenv "APPDATA") "/Estandar SINCAL/lisps/PNDMAKE.lsp")))
    (if sincal-pndmake-file
      (autoload sincal-pndmake-file '("PNDMAKE")))))

;;; =========================================================================
;;; 1. ESCUDO SINCAL (VARIABLES DE ENTORNO)
;;; =========================================================================
(if (/= (getvar "MIRRTEXT") 0) (setvar "MIRRTEXT" 0))
(if (/= (getvar "FIELDEVAL") 31) (setvar "FIELDEVAL" 31))
(setvar "DYNMODE" 3)

;;; =========================================================================
;;; 2. INYECCIÓN Y ORDENAMIENTO DE PROPIEDADES CUSTOM (Macro a Micro)
;;; =========================================================================
(defun SINCAL:AutoCrearPropiedad (/ acadObj doc props listaProps num i k v existingProps propName propDefault existingData valToAdd)
  (setq acadObj (vlax-get-acad-object))
  (setq doc (vlax-get-property acadObj 'ActiveDocument))
  (setq props (vlax-get-property doc 'SummaryInfo))

  ;; A. ORDEN JERÁRQUICO MAESTRO (Macro a Micro)
  (setq listaProps
    '(
      ("Region"                  . "Ingrese region")
      ("Provincia"               . "Ingrese provincia")
      ("Comuna"                  . "Ingrese comuna")
      ("Sector"                  . "Ingrese sector")
      ("Tramo"                   . "Ingrese tramo")
      ("Nombre_Estructura"       . "Ingrese nombre estructura")
      ("DM_Inicio"               . "Ingrese DM inicio")
      ("DM_Fin"                  . "Ingrese DM fin")
      ("Coordenada_Este_Inicio"  . "Ingrese Este inicio")
      ("Coordenada_Norte_Inicio" . "Ingrese Norte inicio")
      ("Coordenada_Este_Fin"     . "Ingrese Este fin")
      ("Coordenada_Norte_Fin"    . "Ingrese Norte fin")
      ("Dibujante"               . "DIBUJANTE")
      ("Fecha_Inf"               . "F_INF")
      ("Fecha_Rev"               . "F_REV")
      ("Revision"                . "REV")
      ("Comentario-rev"          . "Ingrese comentario revision")
      ("No_total_planos"         . "Ingrese numero total de planos")
      ("Nombre_Plano"            . "Ingrese nombre plano")
     )
  )

  ;; B. RESPALDAR DATOS EXISTENTES EN RAM
  (setq existingProps nil)
  (setq num (vla-NumCustomInfo props))
  (setq i 0)
  (while (< i num)
    (vla-GetCustomByIndex props i 'k 'v)
    ;; Guardamos como: ("CLAVE_MAYUSCULA" "ClaveOriginal" . "Valor")
    (if (not (assoc (strcase k) existingProps))
      (setq existingProps (append existingProps (list (cons (strcase k) (cons k v)))))
    )
    (setq i (1+ i))
  )

  ;; C. LIMPIAR EL LIENZO (Evita duplicados y desorden)
  (while (> (vla-NumCustomInfo props) 0)
    (vl-catch-all-apply 'vla-RemoveCustomByIndex (list props 0))
  )

  ;; D. INYECTAR PROPIEDADES EN EL ORDEN MAESTRO
  (foreach prop listaProps
    (setq propName (car prop))
    (setq propDefault (cdr prop))
    
    ;; Buscar si el archivo ya tenía esta propiedad (Sin importar mayúsculas)
    (setq existingData (assoc (strcase propName) existingProps))
    
    (if existingData
      (progn
        (setq valToAdd (cddr existingData)) ;; Rescatar valor antiguo
        ;; Eliminar de la lista de respaldo para que no se duplique luego
        (setq existingProps (vl-remove existingData existingProps))
      )
      ;; Si es nueva, poner valor por defecto
      (setq valToAdd propDefault)
    )
    
    (vl-catch-all-apply 'vla-AddCustomInfo (list props propName valToAdd))
  )

  ;; E. REINYECTAR PROPIEDADES HUÉRFANAS (Otras que el usuario haya creado a mano)
  (foreach remaining existingProps
    (vl-catch-all-apply 'vla-AddCustomInfo (list props (cadr remaining) (cddr remaining)))
  )

  (princ)
)

;;; =========================================================================
;;; 3. CREACIÓN DE ESCALAS AUSENTES (CONSERVA LAS EXISTENTES)
;;; =========================================================================
(defun SINCAL:GenerarEscalas (/ SINCAL:ExisteEscala SINCAL:CrearEscala listaEscalas origCmdEcho esc)
  (setq origCmdEcho (getvar "CMDECHO"))
  (setvar "CMDECHO" 0)

  (defun SINCAL:ExisteEscala (nombre / dict exists entdata item)
    (setq exists nil)
    (if (setq dict (dictsearch (namedobjdict) "ACAD_SCALELIST"))
      (foreach item dict
        (if (and (= (car item) 350) (not exists))
          (progn
            (setq entdata (entget (cdr item)))
            (if (= (strcase (cdr (assoc 300 entdata))) (strcase nombre))
              (setq exists T)
            )
          )
        )
      )
    )
    exists
  )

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
  
  (foreach esc listaEscalas
    (SINCAL:CrearEscala (car esc) (cdr esc))
  )
  
  (setvar "CMDECHO" origCmdEcho)
  (princ)
)

;;; =========================================================================
;;; 4. HERRAMIENTAS DE COLOR ACTIVEX (C0 - C9)
;;; =========================================================================
(defun CambiarColor (col / ss i ent obj)
  (setq ss (ssget "_I"))
  (if (not ss) (setq ss (ssget)))
  (if ss
    (progn
      (setq i 0)
      (repeat (sslength ss)
        (setq ent (ssname ss i))
        (setq obj (vlax-ename->vla-object ent))
        (vl-catch-all-apply 'vla-put-Color (list obj col))
        (setq i (1+ i))
      )
    )
  )
  (princ)
)

(defun c:c1 () (CambiarColor 1))
(defun c:c2 () (CambiarColor 2))
(defun c:c3 () (CambiarColor 3))
(defun c:c4 () (CambiarColor 4))
(defun c:c5 () (CambiarColor 5))
(defun c:c6 () (CambiarColor 6))
(defun c:c7 () (CambiarColor 7))
(defun c:c8 () (CambiarColor 8))
(defun c:c9 () (CambiarColor 9))
(defun c:c0 () (CambiarColor 256))

;;; =========================================================================
;;; EJECUCIÓN AUTOMÁTICA AL ABRIR EL PLANO
;;; =========================================================================
;; Core Console puede no exponer ActiveDocument mediante COM. Cada tarea se
;; aísla para que esa limitación no impida cargar escalas ni ejecutar el SCR.
(vl-catch-all-apply 'SINCAL:AutoCrearPropiedad '())
(vl-catch-all-apply 'SINCAL:GenerarEscalas '())
(princ "\nSINCAL listo. Escribe SINCALISP para consultar los comandos")
(princ)
