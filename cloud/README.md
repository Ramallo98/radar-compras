# RADAR independiente en Google Cloud
Proyecto exclusivo con ID radar-*; nunca usar CONTAFIA. No desplegado.
Servicio Cloud Run privado, CPU por solicitud, mínimo 0, máximo 1 instancia,
concurrencia 1. Cloud Scheduler invoca POST /tick con OIDC cada minuto.
Firestore Native: radar_bot/demo, subcolección trades. Cuenta nueva virtual;
no importa datos del navegador ni publica operaciones en GitHub.
El servicio usa ADC con una cuenta de servicio dedicada y roles/datastore.user.
Scheduler usa otra identidad con roles/run.invoker solo en el servicio.
Crear primero proyecto, facturación, presupuesto y Firestore; revisar cuotas y
costes de red/build/registro. No habilitar el scheduler hasta comprobar el
endpoint y aprobar el gasto. No conectar dinero real.
La interfaz web privada con Firebase Auth y la migración de cartera personal
todavía no están implementadas. El servicio no expone datos de cartera.
