/* DYNAMIC VERSION - CACHE BUSTED - FORCE RELOAD */
// 백엔드 API URL 설정 (현재 페이지와 같은 서버 사용)
const API_BASE_URL = '';
console.log('✅ MedLit Platform (Dynamic Version) loaded successfully - ' + new Date().toISOString());

let statusCheckInterval = null;
let analysisStatusInterval = null;
let collectionData = null;
let currentGithubReport = null;

function convertMarkdownToHTML(text) {
    if (!text) return '';
    
    let html = text.trim();
    
    html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/\*(.+?)\*/g, '<em>$1</em>');
    
    const tableRegex = /\|(.+)\|\n\|[-:\s|]+\|\n((?:\|.+\|\n?)+)/g;
    html = html.replace(tableRegex, (match, header, rows) => {
        const headers = header.split('|').map(h => h.trim()).filter(h => h);
        const rowData = rows.trim().split('\n').map(row => 
            row.split('|').map(cell => cell.trim()).filter(cell => cell)
        );
        
        return `__TABLE_START__<div style="margin: 0.25rem 0;"><table style="width: 100%; border-collapse: collapse; margin: 0; background: rgba(255, 255, 255, 0.05); border-radius: 0.5rem; overflow: hidden;"><thead><tr style="background: rgba(139, 92, 246, 0.2);">${headers.map(h => `<th style="padding: 0.75rem; text-align: left; color: #c4b5fd; font-weight: 600; border-bottom: 2px solid rgba(139, 92, 246, 0.3);">${h}</th>`).join('')}</tr></thead><tbody>${rowData.map(row => `<tr style="border-bottom: 1px solid rgba(255, 255, 255, 0.1);">${row.map(cell => `<td style="padding: 0.75rem; color: rgba(255, 255, 255, 0.9);">${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>__TABLE_END__`;
    });
    
    html = html.replace(/\n/g, '<br>');
    
    html = html.replace(/(<br>\s*)+__TABLE_START__/g, '__TABLE_START__');
    html = html.replace(/__TABLE_END__(<br>\s*)+/g, '__TABLE_END__');
    
    html = html.replace(/__TABLE_START__/g, '');
    html = html.replace(/__TABLE_END__/g, '');
    
    html = html.replace(/(<br>\s*){2,}/g, '<br>');
    
    return html;
}

document.addEventListener('DOMContentLoaded', () => {
    loadSources();
    setupTabs();
    setupResultTabs();
    updateActionDescription();
});

function setupTabs() {
    const tabBtns = document.querySelectorAll('.tab-btn-modern[data-tab]');
    const tabContents = document.querySelectorAll('.tab-content');
    
    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            const tabName = btn.dataset.tab;
            if (!tabName) return;
            
            tabBtns.forEach(b => b.classList.remove('active'));
            tabContents.forEach(c => c.classList.remove('active'));
            
            btn.classList.add('active');
            const tabContent = document.getElementById(tabName);
            if (tabContent && tabContent.classList.contains('tab-content')) {
                tabContent.classList.add('active');
            }
            
            if (tabName === 'analysis') {
                loadAnalysisFiles();
            } else if (tabName === 'llm-analysis') {
                loadLLMCollections();
            } else if (tabName === 'github-report') {
                generateGithubReport();
            }
        });
    });
}

function setupResultTabs() {
    const tabBtns = document.querySelectorAll('.result-tab-btn-modern[data-result-tab]');
    
    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            const tabName = btn.dataset.resultTab;
            if (!tabName) return;
            
            switchResultTab(tabName);
        });
    });
}

function switchResultTab(tabName) {
    // 모든 탭 버튼의 active 클래스 제거
    const tabBtns = document.querySelectorAll('.result-tab-btn-modern');
    tabBtns.forEach(btn => btn.classList.remove('active'));
    
    // 모든 탭 콘텐츠 숨기기
    const tabContents = document.querySelectorAll('.result-tab-content');
    tabContents.forEach(content => content.style.display = 'none');
    
    // 선택된 탭 활성화
    const selectedBtn = document.querySelector(`.result-tab-btn-modern[data-result-tab="${tabName}"]`);
    if (selectedBtn) {
        selectedBtn.classList.add('active');
    }
    
    // 선택된 콘텐츠 표시
    const selectedTab = document.getElementById(`${tabName}Tab`);
    if (selectedTab) {
        selectedTab.style.display = 'block';
    }
}

async function loadSources() {
    try {
        const response = await fetch(`${API_BASE_URL}/api/sources`);
        const sources = await response.json();
        
        const grid = document.getElementById('sourcesGrid');
        grid.innerHTML = '';
        
        sources.forEach(source => {
            const card = document.createElement('div');
            card.className = 'source-card-modern';
            card.dataset.code = source.code;
            
            card.innerHTML = `
                <div class="checkbox-custom"></div>
                <span class="source-name">${source.name}</span>
            `;
            
            card.addEventListener('click', () => {
                card.classList.toggle('selected');
                updateActionDescription();
            });
            
            grid.appendChild(card);
        });
        
        updateActionDescription();
    } catch (error) {
        console.error('소스 로딩 실패:', error);
    }
}

function selectAllSources() {
    const cards = document.querySelectorAll('.source-card-modern');
    const allSelected = Array.from(cards).every(card => card.classList.contains('selected'));
    
    cards.forEach(card => {
        if (allSelected) {
            card.classList.remove('selected');
        } else {
            card.classList.add('selected');
        }
    });
    
    updateActionDescription();
}

function updateActionDescription() {
    const selectedCount = document.querySelectorAll('.source-card-modern.selected').length;
    const keywords = document.getElementById('keywords').value.trim();
    const desc = document.getElementById('actionDescription');
    
    if (desc) {
        desc.textContent = `선택된 ${selectedCount}개 소스에서 ${keywords ? '키워드 기반' : '전체'} 데이터를 수집합니다.`;
    }
}

document.getElementById('keywords')?.addEventListener('input', updateActionDescription);

async function startCollection() {
    const selectedSources = Array.from(document.querySelectorAll('.source-card-modern.selected'))
        .map(card => card.dataset.code);
    
    if (selectedSources.length === 0) {
        alert('최소 하나 이상의 데이터 소스를 선택해주세요.');
        return;
    }
    
    const startYear = document.getElementById('startYear').value;
    const startMonth = document.getElementById('startMonth').value.padStart(2, '0');
    const startDay = document.getElementById('startDay').value.padStart(2, '0');
    const endYear = document.getElementById('endYear').value;
    const endMonth = document.getElementById('endMonth').value.padStart(2, '0');
    const endDay = document.getElementById('endDay').value.padStart(2, '0');
    
    if (!startYear || !startMonth || !startDay || !endYear || !endMonth || !endDay) {
        alert('수집 기간을 모두 입력해주세요.');
        return;
    }
    
    const startDate = `${startYear}-${startMonth}-${startDay}`;
    const endDate = `${endYear}-${endMonth}-${endDay}`;
    const keywords = document.getElementById('keywords').value;
    
    const data = {
        sources: selectedSources,
        start_date: startDate,
        end_date: endDate,
        keywords: keywords
    };
    
    try {
        const response = await fetch(`${API_BASE_URL}/api/collect`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(data)
        });
        
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || '수집 시작 실패');
        }
        
        // 다른 진행도 숨기고 수집 진행도만 표시
        hideAllProgressSections();
        document.getElementById('progressSection').style.display = 'block';
        document.getElementById('successSection').style.display = 'none';
        document.getElementById('startBtn').disabled = true;
        
        statusCheckInterval = setInterval(checkStatus, 1000);
        
    } catch (error) {
        alert('오류: ' + error.message);
    }
}

// 모든 진행도 섹션을 숨기는 헬퍼 함수
function hideAllProgressSections() {
    const sections = ['progressSection', 'analysisProgress', 'llmAnalysisProgress'];
    sections.forEach(sectionId => {
        const section = document.getElementById(sectionId);
        if (section) section.style.display = 'none';
    });
}

async function checkStatus() {
    try {
        const response = await fetch(`${API_BASE_URL}/api/status`);
        const status = await response.json();
        
        const progressFill = document.getElementById('progressFill');
        const progressPercent = document.getElementById('progressPercent');
        const currentStep = document.getElementById('currentStep');
        
        if (progressFill) progressFill.style.width = status.progress + '%';
        if (progressPercent) progressPercent.textContent = status.progress + '%';
        if (currentStep) {
            currentStep.textContent = status.current_source ? 
                `[${status.current_source.toUpperCase()}] ${status.message}` : status.message;
        }
        
        if (!status.running && status.progress === 100) {
            clearInterval(statusCheckInterval);
            displaySuccess(status.results);
        }
    } catch (error) {
        console.error('상태 확인 실패:', error);
    }
}

function displaySuccess(results) {
    const totalDocs = results.reduce((sum, r) => sum + (r.count || 0), 0);
    const successCount = results.filter(r => r.status === 'success').length;
    
    collectionData = {
        totalDocuments: totalDocs,
        sources: results.filter(r => r.status === 'success').length,
        results: results
    };
    
    document.getElementById('progressSection').style.display = 'none';
    document.getElementById('successSection').style.display = 'block';
    document.getElementById('startBtn').disabled = false;
    
    const successText = document.getElementById('successText');
    if (successText) {
        successText.textContent = `총 ${totalDocs}개의 문서가 수집되었습니다.`;
    }
    
    const statsGrid = document.getElementById('statsGrid');
    if (statsGrid) {
        statsGrid.innerHTML = `
            <div class="stat-item">
                <div class="stat-value" style="color: #86efac;">${totalDocs}</div>
                <div class="stat-label">수집된 문서</div>
            </div>
            <div class="stat-item">
                <div class="stat-value" style="color: #93c5fd;">${results.length}</div>
                <div class="stat-label">데이터 소스</div>
            </div>
            <div class="stat-item">
                <div class="stat-value" style="color: #c4b5fd;">${successCount}</div>
                <div class="stat-label">성공한 수집</div>
            </div>
            <div class="stat-item">
                <div class="stat-value" style="color: #fde047;">100%</div>
                <div class="stat-label">수집 완료율</div>
            </div>
        `;
    }
    
    displayResults(results);
}

function displayResults(results) {
    const card = document.getElementById('resultsCard');
    const grid = document.getElementById('resultsGrid');
    
    if (!card || !grid) return;
    
    grid.innerHTML = '';
    
    results.forEach(result => {
        const resultCard = document.createElement('div');
        resultCard.className = 'result-card-modern';
        
        const statusColor = result.status === 'success' ? '#86efac' : '#fca5a5';
        const statusText = result.status === 'success' ? 
            `✅ ${result.count}개 수집` : `❌ ${result.error || '실패'}`;
        
        resultCard.innerHTML = `
            <div style="margin-bottom: 0.5rem;">
                <h4 style="color: white; font-weight: 600; margin-bottom: 0.25rem;">${result.source.toUpperCase()}</h4>
                <p style="font-size: 0.75rem; color: rgba(255, 255, 255, 0.6);">${result.file || '-'}</p>
            </div>
            <div style="font-size: 0.875rem; color: ${statusColor};">${statusText}</div>
        `;
        
        grid.appendChild(resultCard);
    });
    
    card.style.display = 'block';
}

function proceedToAnalysis() {
    const analysisTab = document.querySelector('.tab-btn-modern[data-tab="analysis"]');
    if (analysisTab) {
        analysisTab.click();
    }
}

async function loadAnalysisFiles() {
    try {
        const response = await fetch(`${API_BASE_URL}/api/collections`);
        const sessions = await response.json();
        
        const container = document.getElementById('filesList');
        container.innerHTML = '';
        
        if (sessions.length === 0) {
            container.innerHTML = `
                <div style="text-align: center; padding: 3rem;">
                    <svg width="64" height="64" fill="rgba(255, 255, 255, 0.3)" viewBox="0 0 20 20" style="margin: 0 auto 1rem;">
                        <path d="M9 2a1 1 0 000 2h2a1 1 0 100-2H9z"/>
                        <path fill-rule="evenodd" d="M4 5a2 2 0 012-2 3 3 0 003 3h2a3 3 0 003-3 2 2 0 012 2v11a2 2 0 01-2 2H6a2 2 0 01-2-2V5zm3 4a1 1 0 000 2h.01a1 1 0 100-2H7zm3 0a1 1 0 000 2h3a1 1 0 100-2h-3zm-3 4a1 1 0 100 2h.01a1 1 0 100-2H7zm3 0a1 1 0 100 2h3a1 1 0 100-2h-3z" clip-rule="evenodd"/>
                    </svg>
                    <p style="color: rgba(255, 255, 255, 0.6); font-size: 1rem; margin-bottom: 0.5rem;">수집된 데이터가 없습니다</p>
                    <p style="color: rgba(255, 255, 255, 0.4); font-size: 0.875rem;">먼저 수집 탭에서 데이터를 수집해주세요.</p>
                </div>
            `;
            return;
        }
        
        // 1단계: 세션 선택 영역
        const sessionSelectSection = document.createElement('div');
        sessionSelectSection.style.marginBottom = '1.5rem';
        sessionSelectSection.innerHTML = `
            <label style="display: block; color: rgba(255, 255, 255, 0.9); font-size: 0.875rem; font-weight: 600; margin-bottom: 0.5rem;">
                📁 수집 세션 선택
            </label>
            <select id="sessionSelect">
                <option value="">세션을 선택하세요</option>
            </select>
        `;
        container.appendChild(sessionSelectSection);
        
        const sessionSelect = document.getElementById('sessionSelect');
        sessions.forEach(session => {
            const option = document.createElement('option');
            option.value = session.session_id;
            const dateText = session.date ? new Date(session.date).toLocaleString('ko-KR', {
                year: 'numeric',
                month: '2-digit',
                day: '2-digit',
                hour: '2-digit',
                minute: '2-digit'
            }) : '';
            
            const prefix = session.is_merged ? '🔀 [병합] ' : '';
            const sourcesText = session.sources && session.sources.length > 0 ? session.sources.join(', ') : 'MERGED';
            
            option.textContent = `${prefix}${session.session_id} (${sourcesText}) - ${session.total_docs}개 문서 - ${dateText}`;
            sessionSelect.appendChild(option);
        });
        
        // 2단계: 출처별 파일 목록 영역
        const sourceFilesSection = document.createElement('div');
        sourceFilesSection.id = 'sourceFilesSection';
        sourceFilesSection.style.display = 'none';
        sourceFilesSection.innerHTML = `
            <label style="display: block; color: rgba(255, 255, 255, 0.9); font-size: 0.875rem; font-weight: 600; margin-bottom: 0.5rem;">
                📂 출처별 파일 선택
            </label>
            <div id="sourceFilesList" style="display: flex; flex-direction: column; gap: 0.5rem;">
            </div>
        `;
        container.appendChild(sourceFilesSection);
        
        sessionSelect.addEventListener('change', async (e) => {
            const sessionId = e.target.value;
            if (!sessionId) {
                sourceFilesSection.style.display = 'none';
                return;
            }
            await loadSessionFiles(sessionId);
        });
        
    } catch (error) {
        console.error('파일 목록 로드 실패:', error);
    }
}

async function loadSessionFiles(sessionId) {
    try {
        const response = await fetch(`${API_BASE_URL}/api/session-files/${sessionId}`);
        const files = await response.json();
        
        const sourceFilesSection = document.getElementById('sourceFilesSection');
        const sourceFilesList = document.getElementById('sourceFilesList');
        
        if (files.length === 0) {
            sourceFilesList.innerHTML = `
                <p style="color: rgba(255, 255, 255, 0.5); font-size: 0.875rem;">이 세션에 파일이 없습니다.</p>
            `;
            sourceFilesSection.style.display = 'block';
            return;
        }
        
        const filesBySource = {};
        files.forEach(file => {
            if (!filesBySource[file.source]) {
                filesBySource[file.source] = [];
            }
            filesBySource[file.source].push(file);
        });
        
        sourceFilesList.innerHTML = '';
        
        Object.entries(filesBySource).forEach(([source, sourceFiles]) => {
            sourceFiles.forEach(file => {
                const fileCard = document.createElement('div');
                fileCard.className = 'file-item-modern';
                fileCard.dataset.path = file.path;
                fileCard.dataset.source = source;
                
                const sizeKB = (file.size / 1024).toFixed(1);
                const checkboxId = `file-${file.path.replace(/\//g, '-')}`;
                
                fileCard.innerHTML = `
                    <label class="checkbox-modern" style="margin: 0; padding: 0; background: rgba(139, 92, 246, 0.05); border: 1px solid rgba(139, 92, 246, 0.2); border-radius: 0.5rem; padding: 0.75rem; display: flex; align-items: center; gap: 0.75rem; cursor: pointer;">
                        <input type="checkbox" id="${checkboxId}" style="width: 1.25rem; height: 1.25rem; cursor: pointer; accent-color: #8b5cf6;">
                        <div style="flex: 1;">
                            <div style="font-size: 0.875rem; font-weight: 600; color: white; margin-bottom: 0.25rem;">
                                [${source}] ${file.file}
                            </div>
                            <div style="font-size: 0.75rem; color: #94a3b8;">
                                📄 ${file.doc_count}개 문서 · 💾 ${sizeKB} KB
                            </div>
                        </div>
                    </label>
                `;
                
                const checkbox = fileCard.querySelector('input[type="checkbox"]');
                checkbox.addEventListener('change', () => {
                    if (checkbox.checked) {
                        fileCard.classList.add('selected');
                    } else {
                        fileCard.classList.remove('selected');
                    }
                });
                
                sourceFilesList.appendChild(fileCard);
            });
        });
        
        sourceFilesSection.style.display = 'block';
        
    } catch (error) {
        console.error('세션 파일 로드 실패:', error);
        alert('파일 목록을 불러오는데 실패했습니다: ' + error.message);
    }
}

async function loadLLMCollections() {
    try {
        const response = await fetch(`${API_BASE_URL}/api/llm-sessions`);
        const sessions = await response.json();
        
        const select = document.getElementById('llmCollectionSelect');
        select.innerHTML = '<option value="">수집한 데이터 세션을 선택하세요</option>';
        
        if (sessions.length === 0) {
            select.innerHTML = '<option value="">수집된 데이터가 없습니다. 먼저 데이터를 수집해주세요.</option>';
            return;
        }
        
        const mergedSessions = sessions.filter(s => s.session.startsWith('merged_'));
        const regularSessions = sessions.filter(s => !s.session.startsWith('merged_'));
        
        if (mergedSessions.length > 0) {
            const mergedGroup = document.createElement('optgroup');
            mergedGroup.label = '📦 병합된 데이터 (여러 출처 통합)';
            mergedSessions.forEach(session => {
                const option = document.createElement('option');
                option.value = session.session;
                const sourceText = session.sources.length > 0 ? session.sources.join(', ') : '알 수 없음';
                option.textContent = `${session.session} (${sourceText})`;
                mergedGroup.appendChild(option);
            });
            select.appendChild(mergedGroup);
        }
        
        if (regularSessions.length > 0) {
            const regularGroup = document.createElement('optgroup');
            regularGroup.label = '📅 일반 수집 세션 (날짜별)';
            regularSessions.forEach(session => {
                const option = document.createElement('option');
                option.value = session.session;
                const sourceText = session.sources.length > 0 ? session.sources.join(', ') : '알 수 없음';
                option.textContent = `${session.session} (${sourceText})`;
                regularGroup.appendChild(option);
            });
            select.appendChild(regularGroup);
        }
    } catch (error) {
        console.error('세션 로드 실패:', error);
        alert('세션을 불러오는데 실패했습니다: ' + error.message);
    }
}

document.getElementById('llmCollectionSelect')?.addEventListener('change', async (e) => {
    const sessionId = e.target.value;
    if (!sessionId) {
        document.getElementById('llmFileSelection').style.display = 'none';
        document.getElementById('llmAnalyzeBtn').disabled = true;
        return;
    }
    
    try {
        const response = await fetch(`/api/collection/${sessionId}/files`);
        const data = await response.json();
        
        const fileList = document.getElementById('llmFileList');
        fileList.innerHTML = '';
        
        // 병합 세션인 경우
        if (data.is_merged && data.merged_file) {
            document.getElementById('llmFileSelection').style.display = 'none';
            document.getElementById('llmAnalyzeBtn').disabled = false;
            
            // 병합 파일 정보를 전역 변수에 저장
            window.llmSelectedSession = {
                sessionId: sessionId,
                isMerged: true,
                mergedFile: data.merged_file
            };
            
            alert(`✅ 병합 데이터 선택됨: ${data.merged_file.doc_count}개 문서\n\nOpenAI API 키를 입력한 후 "LLM 심층 분석 시작" 버튼을 클릭하세요.`);
            return;
        }
        
        // 일반 세션인 경우 - 출처별 파일 선택
        if (data.sources_with_files && data.sources_with_files.length > 0) {
            data.sources_with_files.forEach(sourceData => {
                const sourceSection = document.createElement('div');
                sourceSection.style.marginBottom = '1.5rem';
                
                sourceSection.innerHTML = `
                    <h4 style="color: white; font-size: 0.9rem; margin-bottom: 0.5rem; font-weight: 600;">${sourceData.source}</h4>
                    <div class="file-list-modern"></div>
                `;
                
                const fileListContainer = sourceSection.querySelector('.file-list-modern');
                
                sourceData.files.forEach(file => {
                    const fileItem = createFileItem(sourceData.source, file, sessionId, 'normal');
                    fileListContainer.appendChild(fileItem);
                });
                
                fileList.appendChild(sourceSection);
            });
            
            document.getElementById('llmFileSelection').style.display = 'block';
            window.llmSelectedSession = { sessionId: sessionId, isMerged: false };
        }
    } catch (error) {
        console.error('파일 로드 실패:', error);
        alert('파일 로드 실패: ' + error.message);
    }
});

async function startLLMAnalysis() {
    const openaiKey = document.getElementById('llmOpenaiApiKey')?.value.trim();
    if (!openaiKey) {
        alert('OpenAI API 키를 입력해주세요.');
        return;
    }
    
    let selectedFiles = [];
    
    // 병합 세션인 경우
    if (window.llmSelectedSession?.isMerged) {
        selectedFiles = [{
            source: 'MERGED',
            file: 'merged.json',
            path: window.llmSelectedSession.mergedFile.path
        }];
    } else {
        // 일반 세션 - 파일 선택 필요
        selectedFiles = Array.from(document.querySelectorAll('#llmFileList .file-item-modern.selected'))
            .map(item => ({
                source: item.dataset.source,
                file: item.dataset.file,
                path: item.dataset.path
            }));
        
        if (selectedFiles.length === 0) {
            alert('분석할 파일을 최소 1개 이상 선택해주세요.');
            return;
        }
    }
    
    const data = {
        files: selectedFiles,
        openai_key: openaiKey
    };
    
    try {
        const response = await fetch(`${API_BASE_URL}/api/llm-analyze`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(data)
        });
        
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || 'LLM 분석 시작 실패');
        }
        
        // 다른 진행도 숨기고 LLM 분석 진행도만 표시
        hideAllProgressSections();
        document.getElementById('llmAnalysisProgress').style.display = 'block';
        document.getElementById('llmBatchStatus').style.display = 'none';
        document.getElementById('llmAnalysisResults').style.display = 'none';
        document.getElementById('llmAnalyzeBtn').disabled = true;
        
        llmAnalysisStatusInterval = setInterval(() => checkLLMAnalysisStatus(openaiKey), 2000);
        
    } catch (error) {
        alert('오류: ' + error.message);
    }
}

async function checkLLMAnalysisStatus(openaiKey) {
    try {
        const response = await fetch(`${API_BASE_URL}/api/llm-analysis-status`);
        const status = await response.json();
        
        const analysisFill = document.getElementById('llmAnalysisFill');
        const analysisPercent = document.getElementById('llmAnalysisPercent');
        const analysisStep = document.getElementById('llmAnalysisStep');
        
        if (analysisFill) analysisFill.style.width = status.progress + '%';
        if (analysisPercent) analysisPercent.textContent = status.progress + '%';
        if (analysisStep) analysisStep.textContent = status.message;
        
        if (!status.running && status.batch_id) {
            clearInterval(llmAnalysisStatusInterval);
            document.getElementById('llmAnalyzeBtn').disabled = false;
            currentBatchId = status.batch_id;
            
            const batchIds = status.batch_ids || [status.batch_id];
            
            document.getElementById('llmAnalysisProgress').style.display = 'none';
            document.getElementById('llmBatchStatus').style.display = 'block';
            
            displayBatchStatus({
                batch_id: status.batch_id,
                batch_ids: batchIds,
                status: status.batch_status,
                message: `배치 작업이 제출되었습니다 (${batchIds.length}개 파트). OpenAI에서 처리 중입니다.`
            }, openaiKey);
            
            startBatchStatusPolling(status.batch_id, openaiKey, batchIds);
        } else if (!status.running && !status.batch_id) {
            clearInterval(llmAnalysisStatusInterval);
            document.getElementById('llmAnalyzeBtn').disabled = false;
            alert('분석 실패: ' + status.message);
        }
    } catch (error) {
        console.error('LLM 분석 상태 확인 실패:', error);
    }
}

function displayBatchStatus(batchStatus, openaiKey) {
    const content = document.getElementById('llmBatchStatusContent');
    
    const statusColor = {
        'validating': '#f59e0b',
        'in_progress': '#3b82f6',
        'finalizing': '#8b5cf6',
        'completed': '#10b981',
        'failed': '#ef4444',
        'expired': '#94a3b8',
        'cancelling': '#f59e0b',
        'cancelled': '#64748b'
    };
    
    const statusText = {
        'validating': '유효성 검증 중',
        'in_progress': '처리 중',
        'finalizing': '마무리 중',
        'completed': '완료',
        'failed': '실패',
        'expired': '만료됨',
        'cancelling': '취소 중',
        'cancelled': '취소됨'
    };
    
    let html = `
        <div style="padding: 1rem; background: rgba(30, 41, 59, 0.5); border-radius: 0.75rem; margin-bottom: 1rem;">
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
                <span style="color: #94a3b8; font-size: 0.875rem;">Batch ID</span>
                <span style="color: white; font-family: monospace; font-size: 0.875rem;">${batchStatus.batch_id}</span>
            </div>
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <span style="color: #94a3b8; font-size: 0.875rem;">상태</span>
                <span style="padding: 0.25rem 0.75rem; background: ${statusColor[batchStatus.status] || '#64748b'}30; color: ${statusColor[batchStatus.status] || '#94a3b8'}; border-radius: 0.5rem; font-size: 0.875rem; font-weight: 600;">
                    ${statusText[batchStatus.status] || batchStatus.status}
                </span>
            </div>
        </div>
    `;
    
    if (batchStatus.request_counts) {
        const counts = batchStatus.request_counts;
        html += `
            <div style="padding: 1rem; background: rgba(30, 41, 59, 0.5); border-radius: 0.75rem; margin-bottom: 1rem;">
                <h4 style="color: white; margin-bottom: 0.75rem; font-size: 0.9rem;">요청 상태</h4>
                <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.75rem;">
                    <div style="text-align: center;">
                        <div style="color: #94a3b8; font-size: 0.75rem;">총</div>
                        <div style="color: white; font-size: 1.25rem; font-weight: 600;">${counts.total || 0}</div>
                    </div>
                    <div style="text-align: center;">
                        <div style="color: #94a3b8; font-size: 0.75rem;">완료</div>
                        <div style="color: #10b981; font-size: 1.25rem; font-weight: 600;">${counts.completed || 0}</div>
                    </div>
                    <div style="text-align: center;">
                        <div style="color: #94a3b8; font-size: 0.75rem;">실패</div>
                        <div style="color: #ef4444; font-size: 1.25rem; font-weight: 600;">${counts.failed || 0}</div>
                    </div>
                </div>
            </div>
        `;
    }
    
    if (batchStatus.status === 'completed' && batchStatus.output_file_id) {
        const batchIdsParam = batchStatus.batch_ids ? JSON.stringify(batchStatus.batch_ids) : '[]';
        html += `
            <button class="btn-primary-modern" onclick='downloadBatchResults("${batchStatus.batch_id}", "${batchStatus.output_file_id}", "${openaiKey}", ${batchIdsParam})' style="width: 100%;">
                <svg width="20" height="20" fill="currentColor" viewBox="0 0 20 20">
                    <path fill-rule="evenodd" d="M3 17a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1zm3.293-7.707a1 1 0 011.414 0L9 10.586V3a1 1 0 112 0v7.586l1.293-1.293a1 1 0 111.414 1.414l-3 3a1 1 0 01-1.414 0l-3-3a1 1 0 010-1.414z" clip-rule="evenodd"/>
                </svg>
                <span>분석 결과 보기</span>
            </button>
        `;
    }
    
    content.innerHTML = html;
}

function startBatchStatusPolling(batchId, openaiKey, batchIds = null) {
    const pollInterval = setInterval(async () => {
        try {
            const response = await fetch(`/api/llm-batch-status/${batchId}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                },
                body: JSON.stringify({ openai_key: openaiKey })
            });
            
            if (!response.ok) {
                clearInterval(pollInterval);
                return;
            }
            
            const batchStatus = await response.json();
            if (batchIds) {
                batchStatus.batch_ids = batchIds;
            }
            displayBatchStatus(batchStatus, openaiKey);
            
            // 모든 배치가 완료되면 자동으로 결과 다운로드
            if (batchStatus.status === 'completed' && batchStatus.output_file_id) {
                clearInterval(pollInterval);
                console.log('✅ 모든 배치 완료 - 자동으로 결과 표시 중...');
                await downloadBatchResults(batchId, batchStatus.output_file_id, openaiKey, batchIds);
            } else if (batchStatus.status === 'failed' || batchStatus.status === 'expired' || batchStatus.status === 'cancelled') {
                clearInterval(pollInterval);
            }
        } catch (error) {
            console.error('배치 상태 확인 실패:', error);
            clearInterval(pollInterval);
        }
    }, 10000);
}

async function downloadBatchResults(batchId, outputFileId, openaiKey, batchIds = null) {
    try {
        const payload = {
            openai_key: openaiKey,
            output_file_id: outputFileId
        };
        
        if (batchIds && batchIds.length > 0) {
            payload.batch_ids = batchIds;
        }
        
        const response = await fetch(`/api/llm-download-results/${batchId}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(payload)
        });
        
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || '결과 다운로드 실패');
        }
        
        const data = await response.json();
        displayLLMResults(data.summaries, data.per_source, data.global_summaries);
        
    } catch (error) {
        alert('오류: ' + error.message);
    }
}

function displayLLMResults(summaries, perSource = null, globalSummaries = null) {
    document.getElementById('llmAnalysisResults').style.display = 'block';
    const content = document.getElementById('llmResultsContent');
    
    // 출처 이름 정규화 함수
    const normalizeSourceName = (name) => {
        const nameMap = {
            'nejm': 'NEJM',
            'Nejm': 'NEJM',
            'who': 'WHO',
            'Who': 'WHO',
            'medrxiv': 'medRxiv',
            'Medrxiv': 'medRxiv',
            'ecdc': 'ECDC',
            'Ecdc': 'ECDC',
            'cdc': 'CDC',
            'Cdc': 'CDC',
            'pubmed': 'PubMed',
            'Pubmed': 'PubMed',
            'bmj': 'BMJ',
            'Bmj': 'BMJ',
            'jmc': 'JMCR',
            'Jmc': 'JMCR',
            'idsa': 'IDSA',
            'Idsa': 'IDSA',
            'virology': 'Virology Blog',
            'Virology Blog': 'Virology Blog'
        };
        return nameMap[name] || name;
    };
    
    let html = '';
    
    html += '<h3 style="color: white; font-size: 1.25rem; margin-bottom: 1.5rem;">📊 출처별 통합 분석</h3>';
    
    // perSource를 활용하여 출처별로 통합된 요약 표시 (클러스터 구분 없이)
    if (perSource && Object.keys(perSource).length > 0) {
        Object.keys(perSource).sort().forEach(source => {
            const normalizedSource = normalizeSourceName(source);
            const sourceText = perSource[source];
            
            html += `
                <div style="margin-bottom: 2rem;">
                    <h3 style="color: white; font-size: 1.25rem; margin-bottom: 1rem; padding-bottom: 0.5rem; border-bottom: 2px solid rgba(139, 92, 246, 0.3);">
                        📄 ${normalizedSource}
                    </h3>
                    <div style="background: rgba(30, 41, 59, 0.5); border-radius: 0.75rem; padding: 1.5rem;">
                        <div style="background: rgba(15, 23, 42, 0.5); border-left: 3px solid rgba(139, 92, 246, 0.5); padding: 1.5rem; border-radius: 0.5rem;">
                            <div style="color: #e2e8f0; line-height: 1.8; white-space: pre-wrap;">${sourceText}</div>
                        </div>
                    </div>
                </div>
            `;
        });
    } else {
        // perSource가 없으면 출처별로 모든 요약을 하나로 통합 (클러스터 구분 제거)
        const groupedBySource = {};
        summaries.forEach(summary => {
            const normalizedSource = normalizeSourceName(summary.source);
            if (!groupedBySource[normalizedSource]) {
                groupedBySource[normalizedSource] = [];
            }
            groupedBySource[normalizedSource].push(summary.summary);
        });
        
        Object.keys(groupedBySource).sort().forEach(source => {
            // 출처별 모든 요약을 하나의 텍스트로 합침
            const combinedText = groupedBySource[source].join('\n\n---\n\n');
            
            html += `
                <div style="margin-bottom: 2rem;">
                    <h3 style="color: white; font-size: 1.25rem; margin-bottom: 1rem; padding-bottom: 0.5rem; border-bottom: 2px solid rgba(139, 92, 246, 0.3);">
                        📄 ${source}
                    </h3>
                    <div style="background: rgba(30, 41, 59, 0.5); border-radius: 0.75rem; padding: 1.5rem;">
                        <div style="background: rgba(15, 23, 42, 0.5); border-left: 3px solid rgba(139, 92, 246, 0.5); padding: 1.5rem; border-radius: 0.5rem;">
                            <div style="color: #e2e8f0; line-height: 1.8; white-space: pre-wrap;">${combinedText}</div>
                        </div>
                    </div>
                </div>
            `;
        });
    }
    
    // 2단계: 전체 종합 요약을 마지막에 표시
    if (globalSummaries && globalSummaries.length > 0) {
        html += `
            <div style="background: linear-gradient(135deg, rgba(139, 92, 246, 0.2) 0%, rgba(59, 130, 246, 0.2) 100%); border-radius: 1rem; padding: 2rem; margin-top: 3rem; border: 1px solid rgba(139, 92, 246, 0.3);">
                <h3 style="color: white; font-size: 1.5rem; margin-bottom: 1.5rem; display: flex; align-items: center; gap: 0.75rem;">
                    <svg width="24" height="24" fill="currentColor" viewBox="0 0 20 20">
                        <path d="M9 2a1 1 0 000 2h2a1 1 0 100-2H9z"/>
                        <path fill-rule="evenodd" d="M4 5a2 2 0 012-2 3 3 0 003 3h2a3 3 0 003-3 2 2 0 012 2v11a2 2 0 01-2 2H6a2 2 0 01-2-2V5z" clip-rule="evenodd"/>
                    </svg>
                    🌟 전체 종합 요약 (모든 출처 통합)
                </h3>
                <div style="background: rgba(30, 41, 59, 0.3); border-radius: 0.75rem; padding: 1rem; margin-bottom: 1.5rem;">
                    <p style="color: #94a3b8; font-size: 0.875rem; line-height: 1.6;">
                        위 출처별 인사이트를 종합하여 도출된 핵심 발견 사항입니다.
                    </p>
                </div>
        `;
        
        globalSummaries.forEach((item, idx) => {
            html += `
                <div style="background: rgba(15, 23, 42, 0.6); border-radius: 0.75rem; padding: 1.5rem; ${idx < globalSummaries.length - 1 ? 'margin-bottom: 1rem;' : ''}">
                    ${globalSummaries.length > 1 ? `<div style="color: #a78bfa; font-size: 0.875rem; margin-bottom: 0.75rem; font-weight: 600;">Part ${item.part}</div>` : ''}
                    <div style="color: #e2e8f0; line-height: 1.8; white-space: pre-wrap;">${item.summary}</div>
                </div>
            `;
        });
        
        html += `</div>`;
    }
    
    content.innerHTML = html;
    
    document.getElementById('llmAnalysisResults').scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function generateGithubReport() {
    const title = document.getElementById('githubReportTitle')?.value.trim();
    const params = new URLSearchParams();
    if (title) params.set('title', title);

    try {
        const response = await fetch(`${API_BASE_URL}/api/github-report/preview?${params.toString()}`);
        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || 'GitHub 리포트 생성 실패');
        }

        const report = await response.json();
        currentGithubReport = report;
        renderGithubReport(report);
    } catch (error) {
        alert('GitHub 리포트 생성 중 오류: ' + error.message);
    }
}

function renderGithubReport(report) {
    const result = document.getElementById('githubReportResult');
    const meta = document.getElementById('githubReportMeta');
    const body = document.getElementById('githubReportBody');
    const copyBtn = document.getElementById('copyGithubReportBtn');
    const saveBtn = document.getElementById('saveGithubReportBtn');

    if (!result || !meta || !body) return;

    const riskCounts = report.risk_counts || {};
    meta.innerHTML = `
        <strong>Title:</strong> ${report.title}<br>
        <strong>Files:</strong> ${report.analysis_file || 'none'} / ${report.llm_file || 'none'}<br>
        <strong>Risk buckets:</strong> high ${riskCounts.high || 0}, medium ${riskCounts.medium || 0}, watch ${riskCounts.watch || 0}
    `;
    body.value = report.body || '';
    result.style.display = 'block';
    if (copyBtn) copyBtn.disabled = !body.value;
    if (saveBtn) saveBtn.disabled = !body.value;
}

async function copyGithubReport() {
    const body = document.getElementById('githubReportBody')?.value;
    if (!body) {
        alert('복사할 리포트가 없습니다.');
        return;
    }

    try {
        await navigator.clipboard.writeText(body);
        alert('GitHub 이슈 본문이 클립보드에 복사되었습니다.');
    } catch (error) {
        alert('클립보드 복사 실패: ' + error.message);
    }
}

async function saveGithubReport() {
    const title = document.getElementById('githubReportTitle')?.value.trim();
    try {
        const response = await fetch(`${API_BASE_URL}/api/github-report/save`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({ title })
        });

        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.error || 'GitHub 리포트 저장 실패');
        }

        const report = await response.json();
        currentGithubReport = report;
        renderGithubReport(report);
        alert(`Markdown 리포트가 저장되었습니다: ${report.output_file}`);
    } catch (error) {
        alert('GitHub 리포트 저장 중 오류: ' + error.message);
    }
}
// Cache busting: 1761574871
/* Cache bust: 1761575409 */

let mergedFilePath = null;

async function mergeSelectedFiles() {
    const checkboxes = document.querySelectorAll('#sourceFilesList input[type="checkbox"]:checked');
    
    if (checkboxes.length === 0) {
        alert('병합할 파일을 선택해주세요.');
        return;
    }
    
    const selectedFiles = Array.from(checkboxes).map(cb => {
        const parent = cb.closest('.file-item-modern');
        return {
            path: parent.dataset.path,
            source: parent.dataset.source
        };
    });
    
    console.log('🔄 병합 요청:', selectedFiles);
    
    try {
        const response = await fetch(`${API_BASE_URL}/api/merge-selected`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ files: selectedFiles })
        });
        
        console.log('📡 응답 상태:', response.status, response.statusText);
        
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}: ${response.statusText}`);
        }
        
        const result = await response.json();
        console.log('✅ 병합 응답:', result);
        
        if (result.status === 'success') {
            const stats = {
                total_files: result.total_files,
                total_docs_before: result.total_docs_before,
                total_docs_after: result.total_docs_after,
                duplicates_removed: result.duplicates_removed,
                files: result.files
            };
            
            displayMergeResult(stats, result.session_id);
            
            // 병합된 세션과 파일을 자동 선택
            await loadAnalysisFiles();
            await selectMergedSession(result.session_id, result.merged_file);
        } else {
            alert(`❌ 병합 실패: ${result.error || 'Unknown error'}`);
        }
    } catch (error) {
        console.error('❌ 병합 실패 상세:', error);
        console.error('오류 타입:', typeof error);
        console.error('오류 메시지:', error.message);
        console.error('오류 스택:', error.stack);
        alert('파일 병합 중 오류가 발생했습니다: ' + (error.message || JSON.stringify(error)));
    }
}

function displayMergeResult(stats, sessionId) {
    mergedFilePath = `collections/${sessionId}/merged.json`;
    
    const panel = document.getElementById('mergeResultPanel');
    const content = document.getElementById('mergeResultContent');
    
    let html = `
        <div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 1rem; margin-bottom: 1.5rem;">
            <div style="background: rgba(139, 92, 246, 0.1); border-radius: 0.75rem; padding: 1rem; text-align: center;">
                <div style="font-size: 2rem; font-weight: 700; color: #a78bfa; margin-bottom: 0.25rem;">${stats.total_files}</div>
                <div style="font-size: 0.875rem; color: #94a3b8;">파일 수</div>
            </div>
            <div style="background: rgba(59, 130, 246, 0.1); border-radius: 0.75rem; padding: 1rem; text-align: center;">
                <div style="font-size: 2rem; font-weight: 700; color: #60a5fa; margin-bottom: 0.25rem;">${stats.total_docs_before.toLocaleString()}</div>
                <div style="font-size: 0.875rem; color: #94a3b8;">병합 전 문서</div>
            </div>
            <div style="background: rgba(16, 185, 129, 0.1); border-radius: 0.75rem; padding: 1rem; text-align: center;">
                <div style="font-size: 2rem; font-weight: 700; color: #34d399; margin-bottom: 0.25rem;">${stats.total_docs_after.toLocaleString()}</div>
                <div style="font-size: 0.875rem; color: #94a3b8;">병합 후 문서</div>
            </div>
            <div style="background: rgba(245, 158, 11, 0.1); border-radius: 0.75rem; padding: 1rem; text-align: center;">
                <div style="font-size: 2rem; font-weight: 700; color: #fbbf24; margin-bottom: 0.25rem;">${stats.duplicates_removed.toLocaleString()}</div>
                <div style="font-size: 0.875rem; color: #94a3b8;">중복 제거</div>
            </div>
        </div>
        
        <div style="background: rgba(30, 41, 59, 0.5); border-radius: 0.75rem; padding: 1.5rem;">
            <h3 style="color: white; font-size: 1.125rem; margin-bottom: 1rem;">📂 출처별 파일 목록</h3>
            <div style="display: flex; flex-direction: column; gap: 0.75rem;">
    `;
    
    stats.files.forEach(file => {
        const sources = Object.keys(file.sources || {}).join(', ') || 'UNKNOWN';
        const count = file.count || 0;
        html += `
            <div style="display: flex; justify-content: space-between; align-items: center; padding: 0.75rem; background: rgba(15, 23, 42, 0.5); border-radius: 0.5rem;">
                <div>
                    <div style="font-size: 0.875rem; font-weight: 600; color: white; margin-bottom: 0.25rem;">
                        [${sources}] ${file.file}
                    </div>
                    <div style="font-size: 0.75rem; color: #94a3b8;">
                        ${count.toLocaleString()}개 문서
                    </div>
                </div>
            </div>
        `;
    });
    
    html += `
            </div>
        </div>
    `;
    
    content.innerHTML = html;
    panel.style.display = 'block';
    panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function closeMergeResult() {
    document.getElementById('mergeResultPanel').style.display = 'none';
}

async function selectMergedSession(sessionId, mergedFilePath) {
    try {
        console.log('🎯 병합된 세션 자동 선택:', sessionId, mergedFilePath);
        
        // 1. 세션 드롭다운 선택
        const sessionSelect = document.getElementById('sessionSelect');
        if (sessionSelect) {
            sessionSelect.value = sessionId;
            
            // 2. 세션 파일 로드
            await loadSessionFiles(sessionId);
            
            // 3. 잠시 대기 (DOM 업데이트 완료 대기)
            await new Promise(resolve => setTimeout(resolve, 500));
            
            // 4. merged.json 파일을 자동으로 체크
            const checkboxes = document.querySelectorAll('#sourceFilesList input[type="checkbox"]');
            checkboxes.forEach(cb => {
                const parent = cb.closest('.file-item-modern');
                if (parent && parent.dataset.path === mergedFilePath) {
                    cb.checked = true;
                    console.log('✅ 병합 파일 자동 선택:', mergedFilePath);
                }
            });
            
            // 5. 분석 방법 선택 섹션으로 스크롤
            setTimeout(() => {
                scrollToAnalysisMethod();
            }, 1000);
        }
    } catch (error) {
        console.error('세션 자동 선택 실패:', error);
    }
}

function scrollToAnalysisMethod() {
    const methodsCard = document.querySelector('.glass-card:has(.methods-grid)');
    if (methodsCard) {
        methodsCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
}

async function startAnalysis() {
    // 선택된 파일 체크
    const checkboxes = document.querySelectorAll('#sourceFilesList input[type="checkbox"]:checked');
    
    if (checkboxes.length === 0) {
        alert('분석할 파일을 선택해주세요.');
        return;
    }
    
    const selectedFiles = Array.from(checkboxes).map(cb => {
        const parent = cb.closest('.file-item-modern');
        return {
            path: parent.dataset.path,
            source: parent.dataset.source
        };
    });
    
    const methods = {
        tfidf: document.getElementById('method-tfidf')?.checked,
        keybert: document.getElementById('method-keybert')?.checked,
        lda: document.getElementById('method-lda')?.checked,
        bertopic: document.getElementById('method-bertopic')?.checked
    };
    
    const selectedMethods = Object.keys(methods).filter(m => methods[m]);
    
    if (selectedMethods.length === 0) {
        alert('최소 하나 이상의 분석 방법을 선택해주세요.');
        return;
    }
    
    // OpenAI API 키 가져오기
    const openaiApiKey = document.getElementById('openaiApiKey')?.value.trim() || null;
    
    console.log('🔬 분석 시작:', selectedFiles, selectedMethods);
    
    try {
        const requestBody = {
            files: selectedFiles,
            methods: selectedMethods
        };
        
        // OpenAI API 키가 있으면 추가
        if (openaiApiKey) {
            requestBody.openai_key = openaiApiKey;
            console.log('🔑 OpenAI API 키 포함됨');
        }
        
        // 분석 시작 버튼 비활성화
        const startBtn = document.querySelector('button[onclick="startAnalysis()"]');
        if (startBtn) {
            startBtn.disabled = true;
            startBtn.textContent = '분석 진행 중...';
        }
        
        const response = await fetch(`${API_BASE_URL}/api/analyze`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(requestBody)
        });
        
        const result = await response.json();
        console.log('📊 분석 응답:', result);
        
        if (result.error && result.error.includes('이미 분석이 진행 중')) {
            alert('⚠️ 이미 분석이 진행 중입니다. 잠시만 기다려주세요.');
            // 상태 체크 시작 (이미 실행 중인 분석)
            hideAllProgressSections();
            document.getElementById('analysisProgress').style.display = 'block';
            checkAnalysisStatus();
        } else if (result.message || result.status) {
            hideAllProgressSections();
            document.getElementById('analysisProgress').style.display = 'block';
            checkAnalysisStatus();
        } else if (result.error) {
            alert(`분석 시작 실패: ${result.error}`);
            // 버튼 다시 활성화
            if (startBtn) {
                startBtn.disabled = false;
                startBtn.textContent = '분석 시작';
            }
        }
    } catch (error) {
        console.error('분석 시작 실패:', error);
        alert('분석을 시작하는 중 오류가 발생했습니다.');
        // 버튼 다시 활성화
        const startBtn = document.querySelector('button[onclick="startAnalysis()"]');
        if (startBtn) {
            startBtn.disabled = false;
            startBtn.textContent = '분석 시작';
        }
    }
}

async function checkAnalysisStatus() {
    try {
        const response = await fetch(`${API_BASE_URL}/api/analysis-status`);
        const status = await response.json();
        
        const fill = document.getElementById('analysisFill');
        const percent = document.getElementById('analysisPercent');
        const step = document.getElementById('analysisStep');
        
        fill.style.width = status.progress + '%';
        percent.textContent = Math.round(status.progress) + '%';
        step.textContent = status.message || status.step || '진행 중...';
        
        // 진행 중이면 계속 체크
        if (status.running) {
            setTimeout(checkAnalysisStatus, 2000);
        } else if (status.result_file) {
            // 분석 완료 - 결과 파일 가져와서 화면에 표시
            fill.style.width = '100%';
            percent.textContent = '100%';
            step.textContent = '분석 완료! 결과를 확인하세요.';
            
            // 결과 파일 로드 후 화면에 표시
            fetch(`${API_BASE_URL}/api/analysis-results/${status.result_file}`)
                .then(response => response.json())
                .then(results => {
                    // 화면에 결과 표시
                    displayAnalysisResults(results);
                    
                    // 추가로 다운로드 버튼도 제공
                    const resultsDiv = document.getElementById('analysisResults');
                    if (resultsDiv && !document.getElementById('downloadResultBtn')) {
                        const downloadBtn = document.createElement('button');
                        downloadBtn.id = 'downloadResultBtn';
                        downloadBtn.className = 'modern-button';
                        downloadBtn.style.marginTop = '1rem';
                        downloadBtn.textContent = '📥 JSON 결과 다운로드';
                        downloadBtn.onclick = () => {
                            const dataStr = JSON.stringify(results, null, 2);
                            const dataBlob = new Blob([dataStr], {type: 'application/json'});
                            const url = URL.createObjectURL(dataBlob);
                            const link = document.createElement('a');
                            link.href = url;
                            link.download = status.result_file;
                            link.click();
                        };
                        resultsDiv.appendChild(downloadBtn);
                    }
                })
                .catch(error => {
                    console.error('결과 로드 실패:', error);
                    alert('결과를 불러오는데 실패했습니다.');
                });
            
            // 분석 시작 버튼 다시 활성화
            const startBtn = document.querySelector('button[onclick="startAnalysis()"]');
            if (startBtn) {
                startBtn.disabled = false;
                startBtn.textContent = '분석 시작';
            }
        } else if (status.message && status.message.includes('실패')) {
            // 에러 처리
            alert('분석 중 오류 발생: ' + status.message);
            document.getElementById('analysisProgress').style.display = 'none';
            
            // 분석 시작 버튼 다시 활성화
            const startBtn = document.querySelector('button[onclick="startAnalysis()"]');
            if (startBtn) {
                startBtn.disabled = false;
                startBtn.textContent = '분석 시작';
            }
        }
    } catch (error) {
        console.error('상태 확인 실패:', error);
        setTimeout(checkAnalysisStatus, 3000);
    }
}

function displayAnalysisResults(results) {
    console.log('📊 분석 결과 표시:', results);
    
    document.getElementById('analysisProgress').style.display = 'none';
    document.getElementById('analysisResults').style.display = 'block';
    
    // 새로운 구조: results.analysis_results.tfidf.raw_results
    const analysisResults = results.analysis_results || {};
    
    // 키워드 분석 섹션 (TF-IDF + KeyBERT)
    const keywordsSection = document.getElementById('keywordsSection');
    if (keywordsSection) {
        const tfidfData = analysisResults.tfidf;
        const keybertData = analysisResults.keybert;
        
        let keywordsHtml = '';
        
        // 결과가 있을 때만 표시
        if ((tfidfData && tfidfData.raw_results) || (keybertData && keybertData.raw_results)) {
            // 상단: 키워드 리스트 (좌우 분할)
            keywordsHtml += '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; margin-bottom: 2rem;">';
            
            // TF-IDF 키워드
            if (tfidfData && tfidfData.raw_results) {
                keywordsHtml += generateKeywordHTML('tfidf', tfidfData.raw_results, 'TF-IDF');
            } else {
                keywordsHtml += '<div></div>';
            }
            
            // KeyBERT 키워드
            if (keybertData && keybertData.raw_results) {
                keywordsHtml += generateKeywordHTML('keybert', keybertData.raw_results, 'KeyBERT');
            } else {
                keywordsHtml += '<div></div>';
            }
            
            keywordsHtml += '</div>';
            
            // 하단: LLM 해석 (좌우 분할)
            keywordsHtml += '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem;">';
            
            // TF-IDF LLM 해석
            if (tfidfData && tfidfData.llm_interpretation) {
                keywordsHtml += generateLLMInterpretationHTML('TF-IDF', tfidfData.llm_interpretation);
            } else {
                keywordsHtml += '<div></div>';
            }
            
            // KeyBERT LLM 해석
            if (keybertData && keybertData.llm_interpretation) {
                keywordsHtml += generateLLMInterpretationHTML('KeyBERT', keybertData.llm_interpretation);
            } else {
                keywordsHtml += '<div></div>';
            }
            
            keywordsHtml += '</div>';
        } else {
            keywordsHtml = '<p style="color: #9ca3af;">키워드 분석 결과가 없습니다.</p>';
        }
        
        keywordsSection.innerHTML = keywordsHtml;
    }
    
    // 토픽 분석 섹션 (LDA + BERTopic)
    const topicsSection = document.getElementById('topicsSection');
    if (topicsSection) {
        const ldaData = analysisResults.lda;
        const bertopicData = analysisResults.bertopic;
        
        let topicsHtml = '';
        
        // 결과가 있을 때만 표시
        if ((ldaData && ldaData.raw_results) || (bertopicData && bertopicData.raw_results)) {
            // 상단: 토픽 리스트 (좌우 분할)
            topicsHtml += '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; margin-bottom: 2rem;">';
            
            // LDA 토픽
            if (ldaData && ldaData.raw_results) {
                topicsHtml += generateTopicHTML('lda', ldaData.raw_results, 'LDA');
            } else {
                topicsHtml += '<div></div>';
            }
            
            // BERTopic 토픽
            if (bertopicData && bertopicData.raw_results) {
                topicsHtml += generateTopicHTML('bertopic', bertopicData.raw_results, 'BERTopic');
            } else {
                topicsHtml += '<div></div>';
            }
            
            topicsHtml += '</div>';
            
            // 하단: LLM 해석 (좌우 분할)
            topicsHtml += '<div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem;">';
            
            // LDA LLM 해석
            if (ldaData && ldaData.llm_interpretation) {
                topicsHtml += generateLLMInterpretationHTML('LDA', ldaData.llm_interpretation);
            } else {
                topicsHtml += '<div></div>';
            }
            
            // BERTopic LLM 해석
            if (bertopicData && bertopicData.llm_interpretation) {
                topicsHtml += generateLLMInterpretationHTML('BERTopic', bertopicData.llm_interpretation);
            } else {
                topicsHtml += '<div></div>';
            }
            
            topicsHtml += '</div>';
        } else {
            topicsHtml = '<p style="color: #9ca3af;">토픽 분석 결과가 없습니다.</p>';
        }
        
        topicsSection.innerHTML = topicsHtml;
    }
    
    document.getElementById('analysisResults').scrollIntoView({ behavior: 'smooth' });
}

function generateKeywordHTML(method, keywords, methodName) {
    let html = `
        <div style="background: rgba(30, 41, 59, 0.5); border-radius: 0.75rem; padding: 1.5rem; margin-bottom: 1.5rem;">
            <h3 style="color: white; font-size: 1.25rem; margin-bottom: 1.5rem;">📊 ${methodName} 키워드 분석 (상위 50개)</h3>
            <div style="display: grid; gap: 0.5rem;">
    `;
    
    keywords.slice(0, 50).forEach((item, idx) => {
        const percent = ((item.score / keywords[0].score) * 100).toFixed(1);
        html += `
            <div style="display: flex; align-items: center; gap: 1rem; padding: 0.75rem; background: rgba(15, 23, 42, 0.5); border-radius: 0.5rem;">
                <div style="min-width: 2rem; text-align: center; font-weight: 600; color: #94a3b8;">${idx + 1}</div>
                <div style="flex: 1;">
                    <div style="font-size: 0.875rem; font-weight: 600; color: white; margin-bottom: 0.25rem;">${item.keyword}</div>
                    <div style="background: rgba(139, 92, 246, 0.2); height: 0.5rem; border-radius: 0.25rem; overflow: hidden;">
                        <div style="background: linear-gradient(90deg, #8b5cf6, #a78bfa); height: 100%; width: ${percent}%;"></div>
                    </div>
                </div>
                <div style="min-width: 5rem; text-align: right; font-size: 0.875rem; color: #a78bfa;">${item.score.toFixed(4)}</div>
            </div>
        `;
    });
    
    html += `
            </div>
        </div>
    `;
    
    return html;
}

function generateTopicHTML(method, topics, methodName) {
    let html = `
        <div style="background: rgba(30, 41, 59, 0.5); border-radius: 0.75rem; padding: 1.5rem;">
            <h3 style="color: white; font-size: 1.25rem; margin-bottom: 1.5rem;">🔍 ${methodName} 토픽 모델링</h3>
            <div style="display: grid; gap: 1rem;">
    `;
    
    topics.forEach(topic => {
        html += `
            <div style="background: rgba(15, 23, 42, 0.5); border-radius: 0.75rem; padding: 1.5rem; border-left: 3px solid rgba(139, 92, 246, 0.5);">
                <div style="font-size: 1rem; font-weight: 600; color: #a78bfa; margin-bottom: 1rem;">
                    토픽 ${topic.topic_id} (키워드 ${topic.keywords.length}개)
                </div>
                <div style="display: flex; flex-wrap: wrap; gap: 0.5rem;">
                    ${topic.keywords.map(kw => `
                        <span style="background: rgba(139, 92, 246, 0.2); color: #e2e8f0; padding: 0.5rem 1rem; border-radius: 0.5rem; font-size: 0.875rem;">
                            ${kw}
                        </span>
                    `).join('')}
                </div>
            </div>
        `;
    });
    
    html += `
            </div>
        </div>
    `;
    
    return html;
}

function generateLLMInterpretationHTML(methodName, interpretation) {
    return `
        <div style="background: rgba(30, 41, 59, 0.5); border-radius: 0.75rem; padding: 1.5rem; border: 2px solid rgba(139, 92, 246, 0.3);">
            <h3 style="color: #a78bfa; font-size: 1.125rem; margin-bottom: 1rem; display: flex; align-items: center; gap: 0.5rem;">
                <svg style="width: 1.25rem; height: 1.25rem;" fill="currentColor" viewBox="0 0 20 20">
                    <path d="M10 2a6 6 0 00-6 6v3.586l-.707.707A1 1 0 004 14h12a1 1 0 00.707-1.707L16 11.586V8a6 6 0 00-6-6zM10 18a3 3 0 01-3-3h6a3 3 0 01-3 3z"/>
                </svg>
                ${methodName} 방법 AI 해석
            </h3>
            <div style="color: #e2e8f0; line-height: 1.8; font-size: 0.9rem; white-space: pre-wrap;">
                ${formatMarkdown(interpretation)}
            </div>
        </div>
    `;
}

function formatMarkdown(text) {
    if (!text) return '';
    
    let formatted = text;
    
    // 1. 마크다운 표 변환 (가장 먼저 처리)
    const tableRegex = /\|(.+)\|\n\|[-:\s|]+\|\n((?:\|.+\|\n?)+)/g;
    formatted = formatted.replace(tableRegex, (match, header, rows) => {
        // 헤더 파싱
        const headers = header.split('|').map(h => h.trim()).filter(h => h);
        
        // 행 파싱
        const rowsArray = rows.trim().split('\n').map(row => 
            row.split('|').map(cell => cell.trim()).filter(cell => cell)
        );
        
        // HTML 테이블 생성
        let table = '<table style="width: 100%; border-collapse: collapse; margin: 1rem 0; font-size: 0.85rem;">';
        
        // 헤더
        table += '<thead><tr style="background: rgba(139, 92, 246, 0.2); border-bottom: 2px solid rgba(139, 92, 246, 0.5);">';
        headers.forEach(h => {
            table += `<th style="padding: 0.75rem; text-align: left; color: #c4b5fd; font-weight: 600; border: 1px solid rgba(139, 92, 246, 0.3);">${h}</th>`;
        });
        table += '</tr></thead>';
        
        // 본문
        table += '<tbody>';
        rowsArray.forEach((row, idx) => {
            const bgColor = idx % 2 === 0 ? 'rgba(15, 23, 42, 0.3)' : 'rgba(15, 23, 42, 0.5)';
            table += `<tr style="background: ${bgColor};">`;
            row.forEach(cell => {
                table += `<td style="padding: 0.75rem; color: #e2e8f0; border: 1px solid rgba(139, 92, 246, 0.2); vertical-align: top; line-height: 1.6;">${cell}</td>`;
            });
            table += '</tr>';
        });
        table += '</tbody></table>';
        
        return table;
    });
    
    // 2. 제목 변환
    formatted = formatted.replace(/###\s+(.+)/g, '<h4 style="color: white; font-weight: 600; margin: 1.5rem 0 1rem 0; font-size: 1.1rem; border-bottom: 2px solid rgba(139, 92, 246, 0.3); padding-bottom: 0.5rem;">$1</h4>');
    
    // 3. 볼드 텍스트
    formatted = formatted.replace(/\*\*(.+?)\*\*/g, '<strong style="color: #c4b5fd; font-weight: 600;">$1</strong>');
    
    // 4. 리스트 항목 (숫자)
    formatted = formatted.replace(/(\d+)\.\s+\*\*(.+?)\*\*/g, '<div style="margin: 0.5rem 0; padding-left: 1rem;"><strong style="color: #a78bfa;">$1.</strong> <strong style="color: #c4b5fd;">$2</strong></div>');
    
    // 5. 단락 구분
    formatted = formatted.replace(/\n\n/g, '</p><p style="margin: 0.75rem 0; line-height: 1.8;">');
    formatted = formatted.replace(/\n/g, '<br>');
    
    return `<div style="line-height: 1.8;">${formatted}</div>`;
}

function goToHome() {
    const collectionTab = document.querySelector('.tab-btn-modern[data-tab="collection"]');
    if (collectionTab) {
        collectionTab.click();
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
}
