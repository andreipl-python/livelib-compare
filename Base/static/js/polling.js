/*
 * Shared result polling infrastructure (LLC-072).
 *
 * Long-running research/update tasks: polling `/results/<task_id>` по ключу
 * результата до появления значения. Используется premoderation и edit/update
 * modules. 404 (expired/restarted backend) — немедленный terminal error;
 * transient network errors — retry до maxAttempts.
 */

function pollTaskResultKey(taskId,key,onDone,onError){
    let attempts=0;
    const maxAttempts=450;
    function tick(){
        attempts++;
        LLC.api.taskResults(taskId).then(data=>{
            if(data&&data[key]!==undefined){onDone(data[key]);return}
            if(attempts>=maxAttempts){onError('Превышено время ожидания');return}
            setTimeout(tick,2000);
        }).catch(err=>{
            // 404: задача expired/restart — terminal, retry бессмысленен.
            // Прочие ошибки (network/5xx) — transient, retry до maxAttempts.
            if(err&&err.status===404){onError('Задача не найдена');return}
            if(attempts>=maxAttempts){onError('Ошибка опроса результата');return}
            setTimeout(tick,2000);
        });
    }
    tick();
}
function pollResearchResults(taskId,onDone,onError){
    let attempts=0;
    const maxAttempts=450; // ~15 минут при 2с interval — запас на очередь
    function tick(){
        attempts++;
        LLC.api.taskResults(taskId).then(data=>{
            if(data&&data.research_results!==undefined){onDone(data.research_results);return}
            if(attempts>=maxAttempts){onError('Превышено время ожидания поиска');return}
            setTimeout(tick,2000);
        }).catch(err=>{
            if(err&&err.status===404){onError('Задача не найдена');return}
            if(attempts>=maxAttempts){onError('Ошибка повторного поиска');return}
            setTimeout(tick,2000);
        });
    }
    tick();
}
