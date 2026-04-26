/**
 * Dynamic Project/Scene Selection for MiscTile Admin
 * Uses Fetch API (Vanilla JS) and Django Template CSRF Token
 */

document.addEventListener('DOMContentLoaded', function () {
    const projectField = document.getElementById('id_project');
    const sceneField = document.getElementById('id_scene');

    // 1. Get CSRF Token from the Django Form
    const csrfInput = document.querySelector('[name=csrfmiddlewaretoken]');
    const csrfToken = csrfInput ? csrfInput.value : null;

    if (!projectField || !sceneField) return;

    // Helper to update the scene dropdown
    async function updateScenes(projectId) {
        if (!projectId) {
            sceneField.disabled = true;
            sceneField.innerHTML = '<option value="">---------</option>';
            return;
        }

        // Show loading state
        sceneField.disabled = true;
        sceneField.innerHTML = '<option value="">Loading scenes...</option>';

        try {
            // Note: Ensure your URL pattern matches this path
            const response = await fetch(`/api/projects/${projectId}/scenes/`, {
                method: 'GET',
                headers: {
                    'X-CSRFToken': csrfToken,
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest'
                }
            });

            if (!response.ok) {
                throw new Error(`HTTP error! status: ${response.status}`);
            }

            const data = await response.json();

            if (data.length > 0) {
                let options = '<option value="">---------</option>';
                data.forEach(scene => {
                    console.log(scene);
                    options += `<option value="${scene.id}">${scene.name}</option>`;
                });
                sceneField.innerHTML = options;
                sceneField.disabled = false;
            } else {
                sceneField.innerHTML = '<option value="">No scenes available</option>';
                sceneField.disabled = true;
            }
        } catch (error) {
            console.error('Error fetching scenes:', error);
            sceneField.innerHTML = '<option value="">Error loading scenes</option>';
            sceneField.disabled = true;
        }
    }

    // 2. Initial Load
    // If we are editing an existing object, the project field already has a value
    const initialProject = projectField.value;
    if (initialProject) {
        updateScenes(initialProject);
    } else {
        // If creating new, disable scene until project is picked
        sceneField.disabled = true;
    }

    // 3. Listen for Changes
    projectField.addEventListener('change', function () {
        updateScenes(this.value);
    });
});