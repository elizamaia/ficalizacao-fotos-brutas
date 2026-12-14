# -*- coding: utf-8 -*-
"""
Plugin QGIS para Fotos Brutas - Vetor - Resolução Espacial (GSD)

Este algoritmo calcula o Ground Sampling Distance (GSD) de fotografias aéreas brutas a partir
dos seus centros perspectivos. Ele extrai a altitude do terreno através de um Modelo Digital de
Terreno (MDT) e calcula a distância real da aeronave até o solo.

Cálculos:
    - Distância Relativa (Aeronave-Solo): Altura do Voo (atributo) - Altitude do Terreno (MDT)
    - GSD: (Largura do Sensor * Distância Relativa) / (Distância Focal * Largura da Imagem)
    - Validação: Reprova fotografias cujo GSD calculado seja superior ao limite de tolerância estipulado.

Autor: Mestrado - Scripts para QGIS (Agente Gerador)
Data: 17/07/2026
"""

from qgis.core import (
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingParameterVectorLayer,
    QgsProcessingParameterRasterLayer,
    QgsProcessingParameterField,
    QgsProcessingParameterEnum,
    QgsProcessingParameterNumber,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterDefinition,
    QgsProcessingException,
    QgsField,
    QgsFields,
    QgsFeatureSink,
    QgsFeature,
    QgsCoordinateTransform
)
from qgis.PyQt.QtCore import QCoreApplication, QVariant
from datetime import datetime


class AnaliseResolucaoEspacialGSD(QgsProcessingAlgorithm):

    # =========================================================================
    # DEFINIÇÃO DE CONSTANTES DE PARÂMETROS E PRESETS DE CÂMERAS
    # =========================================================================
    INPUT_VECTOR = 'INPUT_VECTOR'
    INPUT_RASTER = 'INPUT_RASTER'
    FIELD_NAME = 'FIELD_NAME'
    FIELD_FLIGHT_HEIGHT = 'FIELD_FLIGHT_HEIGHT'
    
    CAMERA_PRESET = 'CAMERA_PRESET'
    SENSOR_WIDTH = 'SENSOR_WIDTH'
    FOCAL_LENGTH = 'FOCAL_LENGTH'
    IMAGE_WIDTH = 'IMAGE_WIDTH'
    GSD_LIMIT = 'GSD_LIMIT'
    
    OUTPUT_LAYER = 'OUTPUT_LAYER'
    OUTPUT_REPORT = 'OUTPUT_REPORT'

    # Catálogo de câmeras pré-definidas
    CAMERAS = [
        {
            'label': 'UltraCam Eagle Prime AV510 (Focal: 100.5 mm | Sensor: 105.85 mm | Largura: 23010 px)',
            'nome': 'UltraCam Eagle Prime AV510',
            'focal_length': 100.5,
            'sensor_width': 105.85,
            'image_width': 23010
        },
        {
            'label': 'Phase One iXM-100 100MP (Focal: 35.0 mm | Sensor: 43.9 mm | Largura: 11664 px)',
            'nome': 'Phase One iXM-100 100MP',
            'focal_length': 35.0,
            'sensor_width': 43.9,
            'image_width': 11664
        },
        {
            'label': 'Personalizada / Outra câmera (preencher parâmetros manuais abaixo)',
            'nome': 'Personalizada',
            'focal_length': None,
            'sensor_width': None,
            'image_width': None
        }
    ]

    # =========================================================================
    # MÉTODOS OBRIGATÓRIOS DA API QGIS E DESCRIÇÃO DA FERRAMENTA
    # =========================================================================
    def tr(self, string):
        return QCoreApplication.translate('Processing', string)

    def createInstance(self):
        return AnaliseResolucaoEspacialGSD()

    def name(self):
        return 'analise_resolucao_espacial_gsd'

    def displayName(self):
        return self.tr("Fotos Brutas - Vetor - Resolução Espacial (GSD)")

    def group(self):
        return self.tr('Fiscalização Mapeamento SEI')

    def groupId(self):
        return 'fiscalizacao_sei'

    def shortDescription(self):
        return self.tr("Calcula e audita o GSD das fotos aéreas a partir dos centros perspectivos (com altitude) e de um MDT raster.")

    def shortHelpString(self):
        return self.tr(
            "<p>Calcula a Resolução Espacial (<b>GSD</b>) estimada de fotografias aéreas brutas e verifica se os valores atendem ao limite máximo de tolerância estabelecido.</p>"
            "<p><b>Pré-requisitos obrigatórios:</b></p>"
            "<ul>"
            "<li><b>Camada de Pontos (Centros Perspectivos):</b> vetor pontual contendo, na tabela de atributos, o identificador da foto e a <b>altitude de voo (Z)</b> em metros.</li>"
            "<li><b>Camada Raster (MDT):</b> Modelo Digital de Terreno em formato raster cobrindo a área do voo para extração da altitude do solo sob cada ponto (reprojetado automaticamente caso esteja em outro SRC).</li>"
            "</ul>"
            "<p><b>Saídas geradas:</b> camada vetorial com a altitude extraída do terreno, o GSD calculado (cm) e o status de controle de qualidade, além de relatório <code>.txt</code> listando apenas as imagens reprovadas.</p>"
        )

    # =========================================================================
    # INICIALIZAÇÃO DE PARÂMETROS
    # =========================================================================
    def initAlgorithm(self, config=None):
        
        # 1. ENTRADA DE DADOS ESPACIAIS
        self.addParameter(QgsProcessingParameterVectorLayer(
            self.INPUT_VECTOR,
            self.tr("Camada de Pontos (Centros Perspectivos)"),
            types=[QgsProcessing.TypeVectorPoint]
        ))
        self.addParameter(QgsProcessingParameterRasterLayer(
            self.INPUT_RASTER,
            self.tr("Camada Raster (MDT)")
        ))
        
        # 2. MAPEAMENTO DE COLUNAS
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_NAME,
            self.tr("Campo com o nome da foto"),
            parentLayerParameterName=self.INPUT_VECTOR
        ))
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_FLIGHT_HEIGHT,
            self.tr("Campo com a Altura do Voo (Z)"),
            parentLayerParameterName=self.INPUT_VECTOR,
            type=QgsProcessingParameterField.Numeric
        ))
        
        # 3. SELEÇÃO DA CÂMERA E LIMITE DE TOLERÂNCIA
        opcoes_cameras = [cam['label'] for cam in self.CAMERAS]
        self.addParameter(QgsProcessingParameterEnum(
            self.CAMERA_PRESET,
            self.tr("Modelo de Câmera (Configuração Óptica)"),
            options=opcoes_cameras,
            defaultValue=0
        ))

        self.addParameter(QgsProcessingParameterNumber(
            self.GSD_LIMIT,
            self.tr("Limite de Tolerância do GSD (cm)"),
            type=QgsProcessingParameterNumber.Double,
            defaultValue=27.5
        ))

        # 4. PARÂMETROS MANUAIS (OPCIONAIS / AVANÇADOS PARA CÂMERA PERSONALIZADA)
        param_sensor = QgsProcessingParameterNumber(
            self.SENSOR_WIDTH,
            self.tr("[Apenas se 'Personalizada'] Largura do Sensor (mm)"),
            type=QgsProcessingParameterNumber.Double,
            optional=True
        )
        param_sensor.setFlags(param_sensor.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(param_sensor)

        param_focal = QgsProcessingParameterNumber(
            self.FOCAL_LENGTH,
            self.tr("[Apenas se 'Personalizada'] Distância Focal (mm)"),
            type=QgsProcessingParameterNumber.Double,
            optional=True
        )
        param_focal.setFlags(param_focal.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(param_focal)

        param_img_width = QgsProcessingParameterNumber(
            self.IMAGE_WIDTH,
            self.tr("[Apenas se 'Personalizada'] Largura da Imagem (pixels)"),
            type=QgsProcessingParameterNumber.Integer,
            optional=True
        )
        param_img_width.setFlags(param_img_width.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(param_img_width)
        
        # 5. ARQUIVOS DE SAÍDA
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT_LAYER,
            self.tr("Camada de Auditoria de GSD")
        ))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.OUTPUT_REPORT,
            self.tr("Relatório de Reprovações (.txt)"),
            fileFilter='Text files (*.txt)'
        ))

    # =========================================================================
    # MÉTODO PRINCIPAL DE PROCESSAMENTO
    # =========================================================================
    def processAlgorithm(self, parameters, context, feedback):
        
        # Recuperação de parâmetros de entrada
        vector_layer = self.parameterAsVectorLayer(parameters, self.INPUT_VECTOR, context)
        raster_layer = self.parameterAsRasterLayer(parameters, self.INPUT_RASTER, context)
        campo_nome = self.parameterAsString(parameters, self.FIELD_NAME, context)
        campo_altura_voo = self.parameterAsString(parameters, self.FIELD_FLIGHT_HEIGHT, context)
        gsd_limit = self.parameterAsDouble(parameters, self.GSD_LIMIT, context)
        caminho_relatorio = self.parameterAsFileOutput(parameters, self.OUTPUT_REPORT, context)

        # Resolução dos parâmetros da câmera selecionada
        camera_idx = self.parameterAsEnum(parameters, self.CAMERA_PRESET, context)
        camera_selecionada = self.CAMERAS[camera_idx]
        camera_nome = camera_selecionada['nome']

        if camera_selecionada['focal_length'] is not None:
            sensor_width = camera_selecionada['sensor_width']
            focal_length = camera_selecionada['focal_length']
            image_width = camera_selecionada['image_width']
        else:
            # Modo Personalizado: valida se os três campos avançados foram preenchidos
            if (
                parameters.get(self.SENSOR_WIDTH) is None or
                parameters.get(self.FOCAL_LENGTH) is None or
                parameters.get(self.IMAGE_WIDTH) is None
            ):
                raise QgsProcessingException(
                    "Ao selecionar 'Personalizada', é obrigatório preencher Largura do Sensor, "
                    "Distância Focal e Largura da Imagem em Parâmetros Avançados."
                )
            sensor_width = self.parameterAsDouble(parameters, self.SENSOR_WIDTH, context)
            focal_length = self.parameterAsDouble(parameters, self.FOCAL_LENGTH, context)
            image_width = self.parameterAsInt(parameters, self.IMAGE_WIDTH, context)

        feedback.pushInfo(
            f"Câmera selecionada: {camera_nome} | Focal: {focal_length} mm | "
            f"Sensor: {sensor_width} mm | Largura: {image_width} px"
        )

        # Configuração do provedor do raster para extração de valores
        raster_provider = raster_layer.dataProvider()

        # Transformador de SRC (caso vetor e raster estejam em projeções diferentes)
        transformador_src = None
        if vector_layer.crs() != raster_layer.crs():
            transformador_src = QgsCoordinateTransform(
                vector_layer.crs(),
                raster_layer.crs(),
                context.transformContext()
            )
            feedback.pushInfo(
                f"Aviso: Reprojetando coordenadas dos pontos de {vector_layer.crs().authid()} "
                f"para {raster_layer.crs().authid()} durante a amostragem do MDT."
            )
        
        # Preparação dos campos de saída (evitando conflito com campo 'fid' do GeoPackage)
        in_fields = vector_layer.fields()
        out_fields = QgsFields()
        for field in in_fields:
            novo_campo = QgsField(field)
            if novo_campo.name().lower() == 'fid':
                novo_campo.setName('fid_orig')
            out_fields.append(novo_campo)
            
        new_fields = [
            QgsField('alt_terreno', QVariant.Double),
            QgsField('gsd_calc', QVariant.Double),
            QgsField('qc_gsd', QVariant.String)
        ]
        for field in new_fields: 
            out_fields.append(field)

        (sink, dest_id) = self.parameterAsSink(
            parameters,
            self.OUTPUT_LAYER,
            context,
            out_fields,
            vector_layer.wkbType(),
            vector_layer.crs()
        )

        # Inicialização do processamento
        features = vector_layer.getFeatures()
        total = vector_layer.featureCount()
        reprovacoes = {}
        
        feedback.pushInfo("Iniciando extração do MDT e cálculos de GSD...")

        for i, feat in enumerate(features):
            if feedback.isCanceled():
                break

            nome_foto = f"Feicao_{feat.id()}"
            try:
                geom = feat.geometry()
                if geom.isEmpty():
                    raise Exception("Geometria vazia.")

                # Garante obtenção correta do ponto mesmo se a camada for MultiPoint
                ponto_amostra = geom.centroid().asPoint() if geom.isMultipart() else geom.asPoint()

                # Reprojeta o ponto para o SRC do MDT se necessário
                if transformador_src is not None:
                    ponto_amostra = transformador_src.transform(ponto_amostra)
                
                nome_foto = str(feat[campo_nome]) if feat[campo_nome] else f"Feicao_{feat.id()}"
                altura_voo_absoluta = float(feat[campo_altura_voo])
                
                # Extrai a altitude do terreno (MDT)
                alt_terreno = self._extrair_altitude_terreno(raster_provider, ponto_amostra)
                
                if alt_terreno is None:
                    raise Exception("Ponto fora da área de cobertura do MDT ou valor 'NoData'.")

                # Cálculos
                distancia_relativa = altura_voo_absoluta - alt_terreno
                gsd = self._calcular_gsd(sensor_width, focal_length, image_width, distancia_relativa)
                
                # Validação
                status_qc = self._validar_gsd(gsd, gsd_limit)
                
                if status_qc:
                    reprovacoes[nome_foto] = f"GSD calculado: {gsd:.2f} cm (Limite: {gsd_limit} cm)"

                # Gravação na nova camada (mantendo a geometria original no SRC do vetor)
                out_feat = QgsFeature(out_fields)
                out_feat.setGeometry(geom)
                
                atributos_completos = feat.attributes() + [
                    alt_terreno,
                    round(gsd, 2),
                    status_qc
                ]
                
                out_feat.setAttributes(atributos_completos)
                sink.addFeature(out_feat, QgsFeatureSink.FastInsert)

            except Exception as e:
                feedback.reportError(f"Falha ao processar feição '{nome_foto}' (ID: {feat.id()}): {str(e)}")
                reprovacoes[nome_foto] = f"ERRO DE PROCESSAMENTO: {str(e)}"

            if total > 0:
                feedback.setProgress(int((i / total) * 100))

        # Geração do relatório
        info_camera = {
            'nome': camera_nome,
            'focal_length': focal_length,
            'sensor_width': sensor_width,
            'image_width': image_width
        }
        self._gerar_relatorio_txt(caminho_relatorio, reprovacoes, gsd_limit, info_camera)

        return {self.OUTPUT_LAYER: dest_id, self.OUTPUT_REPORT: caminho_relatorio}

    # =========================================================================
    # MÉTODOS AUXILIARES DE CÁLCULO E AUDITORIA
    # =========================================================================

    def _extrair_altitude_terreno(self, raster_provider, ponto_xy):
        """Extrai o valor do pixel da banda 1 do raster na coordenada fornecida."""
        valor, res = raster_provider.sample(ponto_xy, 1)
        if res:
            return float(valor)
        return None

    def _calcular_gsd(self, sensor_width, focal_length, image_width, altura_voo_relativa):
        """
        Calcula o GSD (em centímetros).
        Assume-se que a altura de voo relativa está em metros e a largura do sensor e distância focal em milímetros.
        """
        if focal_length == 0 or image_width == 0:
            raise Exception("Distância focal ou largura da imagem não podem ser zero.")
        
        # Conversão da altura para mm para alinhar com o sensor e a focal
        altura_mm = altura_voo_relativa * 1000 
        gsd_mm = (sensor_width * altura_mm) / (focal_length * image_width)
        
        # Retorna em centímetros
        return gsd_mm / 10.0

    def _validar_gsd(self, gsd_calculado, limite):
        """Retorna 'Reprovado' se o GSD exceder a tolerância estabelecida."""
        if gsd_calculado > limite:
            return "Reprovado"
        return None

    def _gerar_relatorio_txt(self, path, reprovacoes, limite, info_camera):
        """Gera o relatório em .txt, listando apenas os centros perspectivos reprovados."""
        agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        try:
            with open(path, 'w', encoding='utf-8') as f:
                f.write("===============================================================\n")
                f.write("       RELATÓRIO DE AUDITORIA DE RESOLUÇÃO ESPACIAL (GSD)\n")
                f.write("===============================================================\n")
                f.write(f"Data: {agora}\n")
                f.write(f"Câmera: {info_camera['nome']}\n")
                f.write(
                    f"Configuração Óptica: Focal = {info_camera['focal_length']} mm | "
                    f"Sensor = {info_camera['sensor_width']} mm | "
                    f"Largura = {info_camera['image_width']} px\n"
                )
                f.write(f"Limite Máximo de GSD Tolerável: {limite} cm\n")
                f.write("---------------------------------------------------------------\n\n")

                if not reprovacoes:
                    f.write("✓ SUCESSO: Nenhuma fotografia foi reprovada. Todos os valores de GSD estão dentro do limite tolerável.\n")
                else:
                    f.write(f"Total de Fotos Reprovadas: {len(reprovacoes)}\n\n")
                    f.write(f"{'FOTO / IMAGEM':<40} | {'INCONFORMIDADE DETECTADA'}\n")
                    f.write("-" * 80 + "\n")
                    for foto, erro in sorted(reprovacoes.items()):
                        f.write(f"{foto:<40} | {erro}\n")
                
                f.write("\n---------------------------------------------------------------\n")
                f.write("Fim do Relatório de Fiscalização SEI.\n")
        except IOError as e:
            raise QgsProcessingException(f"Erro ao salvar o relatório: {str(e)}")