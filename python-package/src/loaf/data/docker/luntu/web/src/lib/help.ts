// The documentation inside Luntu, in one place. The Help tool shows the topic of what is clicked (data-help="ID" on any
// element), the small i shows one topic (lib/Info.svelte), and About → Guide lists them all in this order.

export interface Topic {
	title: string;
	text: string;
	points?: string[];
	see?: { href: string; text: string };
}

const start = {
	'sidebar': {
		title: 'The sidebar',
		text: 'The way to every page. Overview shows the services, Research holds your trainings and what they use, System operates the deployment.',
		points: [
			'Research and System fold with a click on their name; the sidebar itself hides with the button beside the logo.',
			'An entry that is grey says why: its service is off, stopped or not built yet.',
			'You see only the entries that your account may use.'
		]
	},
	'sidebar.trainings': {
		title: 'Trainings in the sidebar',
		text: 'A training is one workspace from data to a chat model. A pulsing dot marks one with a job at work.',
		points: [
			'With many trainings only those at work, opened lately or created last are listed. Find one by its name, or open All trainings.',
			'The three dots rename or delete a training.'
		],
		see: { href: '#/trainings', text: 'All trainings' }
	},
	'sidebar.status': {
		title: 'Computer and jobs',
		text: 'How busy the GPU and the CPU are, and how many jobs run or wait. Click it for memory, every GPU and the running jobs.'
	},
	'sidebar.account': {
		title: 'Your account',
		text: 'Opens your theme and password. With the permission to manage users you also create accounts there and choose what each one may do.'
	},
	'help.tool': {
		title: 'Help',
		text: 'Press it, then click anything on the page to read what it is for. That click only explains: it starts, changes and deletes nothing.',
		points: ['The keys ? and F1 do the same, F1 also inside a field and in a dialog. Escape ends it.', 'With the keyboard, move to an element with Tab and press Enter.', 'The small i beside a title explains that part directly.'],
		see: { href: '#/about/guide', text: 'Read the whole guide' }
	},
	'working': {
		title: 'What runs now',
		text: 'The jobs that run or wait at this moment, each with its progress. Luntu runs one training job at a time; the others wait in the queue.',
		points: ['You can close the page: jobs go on, and a note tells you when one of yours has ended.'],
		see: { href: '#/jobs', text: 'All jobs' }
	},
	'list.search': {
		title: 'Search a list',
		text: 'Long lists have a search. Type parts of a name in any order; every word must occur in the row.',
		points: ['A short list shows no search.', 'The column titles with an arrow sort the list; a second click turns the order around.']
	},
	'list.pages': {
		title: 'Pages of a list',
		text: 'A long list shows some rows at a time. Choose how many, or turn the page.'
	}
} satisfies Record<string, Topic>;

const training = {
	'page.trainings': {
		title: 'Trainings',
		text: 'Every training with the stage it has reached and what to do next.',
		points: ['Click a name to go on with it.', 'New project starts another one.', 'Deleting a training removes only its record: datasets, checkpoints and models stay.']
	},
	'page.training': {
		title: 'A training',
		text: 'One workspace that leads from data to a chat model in four stages: Data, Train, Evaluate and Release. Work from left to right, or open any stage directly.',
		points: ['Every finished, failed or cancelled step can be repeated; what it produced before stays.', 'Planned steps that you have not started stay in this browser.']
	},
	'training.stages': {
		title: 'The four stages',
		text: 'Each mark shows how far the stage is, and the i beside it tells what is there and what is missing.',
		points: ['✓ done, ! waits for you, × failed, … at work.', 'Data: a dataset to learn from. Train: one or more steps. Evaluate: compare the checkpoints. Release: export one as a chat model.']
	},
	'training.data': {
		title: 'Stage Data',
		text: 'A training needs at least one valid dataset. Add your own here, or use any dataset that is listed below.',
		points: ['Fine-tuning learns from conversations or questions with answers.', 'Continued pre-training reads plain text.', 'Preference tuning compares a good with a bad answer.'],
		see: { href: '#/about/dataset-file-support', text: 'Formats with examples' }
	},
	'training.train': {
		title: 'Stage Train',
		text: 'A training runs one or more steps from top to bottom. The next step can start from the result of the step before it.',
		points: ['The usual order: continued pre-training, then fine-tuning, then preference tuning. Many trainings need fine-tuning only.', 'Steps can wait in the queue for each other, so a whole chain runs unattended.', 'Earlier steps fold away when there are many.']
	},
	'training.evaluate': {
		title: 'Stage Evaluate',
		text: 'The checkpoints of this training with the values that training measured. A lower loss and a higher token accuracy or score are better.',
		points: ['Compare eval loss, not train loss: a train loss that falls while the eval loss rises means that the model learns by heart.', 'The chart shows both losses of one training step over its checkpoints.', 'With many checkpoints the table starts with the best one of each step; All lists every one. All values adds the learning rate and the other details.', 'Evaluate scores a checkpoint again on other data, without training.', 'Click a column title to sort by it.']
	},
	'training.release': {
		title: 'Stage Release',
		text: 'Turns the chosen checkpoint into a chat model in Ollama. Chat goes on meanwhile.',
		points: ['The best checkpoint is chosen already when an evaluation found one.', 'Afterwards an administrator of Open WebUI gives other people access to the model.']
	},
	'step.kind': {
		title: 'Kinds of training steps',
		text: 'The kind decides what the model learns from and how much memory it takes. The three phases stand in their usual order; each one can be used alone.',
		points: [
			'Continued pre-training: reads your documents, to learn a subject.',
			'Fine-tuning (SFT): learns to answer from examples.',
			'Preference tuning (DPO, ORPO, SimPO, CPO, KTO): learns which of two answers is better, after fine-tuning.',
			'LoRA trains a small addition to the model. QLoRA does it on a compressed base with far less GPU memory. Full trains every weight and needs several times the memory.',
			'The number on a button is the free GPU memory from which a model of the chosen size fits, estimated with batch 1 and the default max length. The plan of the step then calculates with your model and data.'
		]
	},
	'step.card': {
		title: 'A planned step',
		text: 'Choose the base model and the data; every other setting has a value already. The text below the settings says what the step will do before you start it.',
		points: ['Drag the grip on the left, or use the arrow keys on it, to change the order.', 'Click the name of the step to choose another kind.', 'Start puts it into the queue.']
	},
	'step.model': {
		title: 'Base model',
		text: 'What the step starts from: a research model, a checkpoint of earlier training, or the result of the step before it.',
		points: ['Get more research models under Models.', 'The result of a step is its best checkpoint when it was evaluated, otherwise its last one.']
	},
	'step.datasets': {
		title: 'Datasets of a step',
		text: 'One or more datasets, which are read as one. Choose single ones or a whole collection at once. Only datasets in a format that this kind of step can learn from can be chosen.'
	},
	'step.evaluation': {
		title: 'Evaluation during training',
		text: 'Shows whether the model learns or only repeats its examples.',
		points: ['Hold out: a share of the data is not trained on and measured instead.', 'Validation dataset: rows of your own, scored at every checkpoint.', 'No evaluation: no best checkpoint can be found, and early stopping is off.']
	},
	'step.epochs': {
		title: 'Epochs',
		text: 'How often the step reads all the data. More epochs learn more, and too many learn the examples by heart: watch the eval loss.'
	},
	'step.batch': {
		title: 'Batch',
		text: 'How many examples are worked on at once: batch per GPU × accumulation. Luntu plans it from the free GPU memory; click it for the reason and to set it yourself.',
		points: ['When the memory runs out, Luntu halves the batch and tries again, at most three times. The result stays the same, it takes longer.']
	},
	'step.more': {
		title: 'More settings of a step',
		text: 'The settings that change results the most, after data and model. An empty field takes the value of the recipe; a changed one is coloured.',
		points: [
			'Learning rate: how big each correction is. Too high makes training unstable, too low learns little.',
			'Max length: tokens per row; longer rows are cut or left out, and longer needs more memory.',
			'LoRA rank: the size of the addition that is trained.',
			'Stop early after: ends the step when this many evaluations in a row bring no better eval loss.'
		]
	},
	'step.advanced': {
		title: 'Advanced settings and presets',
		text: 'Every setting of MS-SWIFT, as a form with a search or as YAML. Save a combination as a preset to use it again.',
		points: ['The number on the button counts what you changed.', 'Reset all returns to the values of the recipe.', 'Import preset file applies the values of a .loaf-preset.json file for this training type; save it as your preset to use it again.']
	},
	'page.presets': {
		title: 'Presets',
		text: 'Good settings for a training step. Guided asks a few questions and explains every value; Expert changes any argument of MS-SWIFT. One preset holds values for pre-training, fine-tuning and preference tuning.',
		points: ['Save it, then choose it with Preset beside Advanced in a training step.', 'Download it as a .loaf-preset.json file and import it here or in the Advanced drawer of a step.', 'The values are estimates from rules of thumb, not measurements: the plan of the step checks them with your model and data.'],
		see: { href: '#/presets', text: 'Presets' }
	},
	'presets.questions': {
		title: 'Your situation',
		text: 'What to train, on which model, data and GPU, and how much time to spend. Every change works the values out again.',
		points: ['Without a model folder, a size in billions of parameters is enough.', 'A dataset fits the maximum length to your rows and the epochs to their number.', 'Quick check runs 30 steps to see that it works; Thorough trains longer with larger adapters.']
	},
	'presets.result': {
		title: 'Suggested values',
		text: 'The values for the chosen training type, each with its reason, the memory they need at batch 1, whether that fits your GPU, and the steps.',
		points: ['QLoRA is chosen when LoRA does not fit; full training only for a small model on a thorough aim.', 'Choose the recipe that it names for the step, so method and values match.', 'Warnings say what to change, for example a smaller model when nothing fits.']
	},
	'presets.expert': {
		title: 'Every argument',
		text: 'The form of the Advanced drawer for each training type, started from the suggested values or from a preset that you edit. Luntu checks every change against the MS-SWIFT schema and estimates the memory again.',
		points: ['Every group of arguments starts folded; its header says how many values it sets. A search opens the groups that match, and a group you open stays open.', 'A value that MS-SWIFT does not accept is marked; such a preset cannot be saved.', 'A training type without values is left out of the preset.']
	},
	'presets.file': {
		title: 'Save or download',
		text: 'Save keeps the preset in your account for every training type that has values. Download writes the same values to a .loaf-preset.json file.',
		points: ['Import file reads such a file; Luntu refuses it with the list of what is wrong and saves nothing.', 'The names of the built-in presets are taken.']
	},
	'presets.saved': {
		title: 'My presets',
		text: 'Your saved presets with the training types they hold. Edit opens one with the values of every training type in the expert mode, the arrow downloads it, the can deletes it.',
		points: ['Saving under the same name replaces the preset after a question; under a new name it becomes a new preset.', 'A saved preset keeps no description: give it again before you download the file.']
	},
	'presets.builtin': {
		title: 'Built-in presets',
		text: 'The presets that come with Luntu, with the training types they hold. They cannot be changed or deleted.',
		points: ['Edit a copy opens its values in the expert mode under a free name such as "rsLoRA (copy)"; saving makes it your own preset.']
	},
	'step.start': {
		title: 'Start a step',
		text: 'Puts the step into the queue. It is grey until a model and a fitting dataset are chosen and the plan has no problem; the reason stands above it.'
	},
	'run.card': {
		title: 'A job',
		text: 'One piece of work with its state. Click it for progress, curves, log and checkpoints.',
		points: ['waiting: needs the step before it. queued: its turn comes. running, succeeded, failed, cancelled.', 'The arrows repeat it, the x cancels it, the red can deletes its entry.']
	}
} satisfies Record<string, Topic>;

const data = {
	'page.datasets': {
		title: 'Datasets',
		text: 'What models learn from. Add data at the top, import or prepare files in the middle, and find every finished dataset at the bottom.',
		points: ['A dataset can be used in every training of its account.']
	},
	'datasets.add': {
		title: 'Add data',
		text: 'Three ways to a dataset. Choose the one that fits what you have.',
		points: ['Upload: a JSONL file, or an archive of documents that you prepare afterwards.', 'Hugging Face: a public dataset by its name, while the deployment is online.', 'Generate: questions and answers that a model writes from a text dataset.']
	},
	'datasets.upload': {
		title: 'Upload',
		text: 'A .jsonl file is checked and becomes a dataset at once. A .tar, .tar.gz or .tgz archive of other files becomes a source that you prepare below.',
		points: ['Each line of a JSONL file is one example.', 'Choose several JSONL files at once to get one dataset from each, together in a collection.', 'Host path reads a file that already lies in the dataset sources folder of this computer, without sending it through the browser.', 'Up to 20 errors are listed when a file does not fit.'],
		see: { href: '#/about/dataset-file-support', text: 'Formats with examples' }
	},
	'datasets.download': {
		title: 'Download from Hugging Face',
		text: 'Type a part of its name and choose a suggestion, or give owner/name or paste the link of its page. Luntu notes the exact version and checks every file. It works only while the deployment is online.',
		points: ['Suggestions show the number of rows and the size of the files when Hugging Face knows them.', 'A link to a branch or a commit (…/tree/REV) downloads that revision.', 'A download is shared by every account. Whoever may delete models may delete it, as a whole.']
	},
	'datasets.generate': {
		title: 'Generate messages',
		text: 'A teacher model reads each row of a text dataset and writes a question with its answer. The result is a dataset for fine-tuning.',
		points: ['Teacher: a chat model of Ollama, or a research model that runs in the training worker.', 'A bigger teacher writes better examples. Read some rows in Preview before you train on them.']
	},
	'datasets.sources': {
		title: 'Files to import or prepare',
		text: 'Files that are not a dataset yet: folders and JSONL files of the dataset sources folder of this computer, and archives that you uploaded.',
		points: ['Import: a folder of JSONL files is checked and joined into one dataset.', 'Prepare: documents, code and tables become a text dataset. Files with secrets are left out, e-mail and IP addresses are replaced, duplicates are removed.', 'Training: the training that the new dataset belongs to.']
	},
	'datasets.list': {
		title: 'List of datasets',
		text: 'The datasets that a step can use. Preview shows the first rows, and for a prepared one what was left out and why.',
		points: ['Format messages or query-response is for fine-tuning, text for continued pre-training, text-label (a question with its answer as label) for evaluation, preference and kto for preference tuning.', 'Invalid means that rows do not fit their format; missing means that its files are gone.', 'A dataset that a running or waiting step needs cannot be deleted.', 'Read-only: the files of the dataset sources folder on this computer. Change them there.',
			'A collection is one line for many datasets: a Hugging Face download with several files, or datasets of yours that you gave the same collection name with the pencil. Unfold it to see each.', 'Preview also says which steps and evaluations used a dataset.']
	}
} satisfies Record<string, Topic>;

const results = {
	'page.checkpoints': {
		title: 'Checkpoints',
		text: 'What training saves on its way: the state of a model after a number of steps. Every training step is one row; unfold it for its checkpoints.',
		points: ['best marks the checkpoint with the best evaluation of its step.', 'Train again repeats the whole step as a new job.', 'Models that you exported from a checkpoint stay when it is deleted.']
	},
	'checkpoints.table': {
		title: 'Values of a checkpoint',
		text: 'Measured while training. Columns without a value are left out, and All values shows the less important ones too.',
		points: ['Step and epoch: how far training was.', 'Train loss: the error on the data it learns from. Eval loss: the error on data it has not seen. Lower is better.', 'Token acc: the share of tokens it predicted. Score: how close its answers are to yours. Higher is better.', 'Grad norm: large jumps mean unstable training.']
	},
	'page.jobs': {
		title: 'Jobs',
		text: 'All work in one list, newest first: trainings, downloads, imports, evaluations and exports.',
		points: ['Click a name for its progress and log.', 'Tick two trainings to compare their curves and settings.', 'Deleting a job removes its entry; what it produced stays.']
	},
	'jobs.filters': {
		title: 'Filter jobs',
		text: 'Narrow the list by kind, name, training or status. Clear filters shows everything again.'
	},
	'page.job': {
		title: 'One job',
		text: 'What the job does now, its curves, its log and the checkpoints that it has saved.',
		points: ['Resume continues a stopped training from its newest complete checkpoint. Train again starts from the beginning.', 'Notes are for you: what you tried and why.', 'An error stands at the top, with a button when Luntu can fix the cause.']
	},
	'page.compare': {
		title: 'Compare two trainings',
		text: 'Their curves in one chart, their scores side by side, and only the settings that differ.'
	},
	'page.evaluation': {
		title: 'Evaluation',
		text: 'Scores finished models on data that you choose, without training. Compare two research models at the top, or score the checkpoints of a training step below.',
		points: ['Use examples that the model was not trained on.', 'The comparison with the base model shows whether training helped.', 'Results are ranked per dataset, the best first: only scores on the same data and limit can be compared.', 'The bar is the score, the upright mark on it the base model. Click a line for every value.']
	},
	'evaluation.models': {
		title: 'Compare two research models',
		text: 'Both models answer the same questions, and Luntu shows their scores and the difference.',
		points: ['Dataset: questions with answers are scored by how close the answers are. A text dataset is scored by loss, where lower is better.', 'Several datasets, or a whole collection, make one evaluation: one score for all, weighted by their rows, and the score on each when you unfold the result.', 'Without a dataset, write one question per line: question | answer.', 'Limit: how many rows are used, of each dataset. 20 give a first impression, more give a steadier score.']
	},
	'evaluation.runs': {
		title: 'Score the checkpoints of a step',
		text: 'One row for each training step with its best result. Evaluate checkpoint opens its form; unfold the row for all results.',
		points: ['By training shows only the steps of one training, in their order, and compares them at the end: each step with its best checkpoint, against the start model and the step before.', 'Results by dataset ranks the checkpoints of all steps against each other.', 'Of many steps you can list only those with results, or those not evaluated yet.', 'Base model on: the model before training is scored too, so that you see the difference.']
	}
} satisfies Record<string, Topic>;

const publish = {
	'page.publish': {
		title: 'Publish to Chat',
		text: 'From a trained model to one that people can chat with, from top to bottom: choose a source, export it, and look after the chat models.',
		points: ['A training has the same export in its Release stage.']
	},
	'publish.sources': {
		title: 'Sources',
		text: 'What can be exported: research models, and the checkpoints of your trainings. Publish puts one into the form below.'
	},
	'publish.research': {
		title: 'Research models',
		text: 'Complete models in the format for training. A step can start from them, and each can be exported to chat.',
		points: ['Unreadable means that the training worker does not know its files.']
	},
	'publish.checkpoints': {
		title: 'Checkpoints by training',
		text: 'Unfold a training for its checkpoints. The one marked best had the best evaluation.'
	},
	'publish.promote': {
		title: 'Research model from a checkpoint',
		text: 'Joins a LoRA checkpoint with its base model, or copies a fully trained one, into a new research model. Use it to go on training from there, or to compare it under Evaluation.',
		points: ['It is not needed for chat: a checkpoint can be exported directly.', 'An existing model is never overwritten.']
	},
	'publish.export': {
		title: 'Export to Open WebUI',
		text: 'Converts the source and adds it to Ollama under the name that you give. Chat goes on meanwhile.',
		points: ['The name is checked while you type. A model of an earlier export of the same name can be replaced; kept versions and other models never are.', 'Afterwards an administrator of Open WebUI gives people access to the model.']
	},
	'export.name': {
		title: 'Model name',
		text: 'The name in chat, such as board-helper or board-helper:v2. Without a part after the colon it is latest.'
	},
	'export.quantization': {
		title: 'Quantization',
		text: 'How much the numbers of the model are rounded. Smaller is faster and needs less memory, and loses some quality.',
		points: ['Q8_0: close to the original, the default.', 'Q6_K and Q5_K_M: in between.', 'Q4_K_M: about half of Q8_0, for large models.', 'F16: not rounded to 8 bits or less, the largest.']
	},
	'export.template': {
		title: 'Chat template',
		text: 'How a conversation is written down for the model. Leave it empty: the checkpoint knows its own. Set it only when answers do not end or show odd marks.'
	},
	'publish.chat': {
		title: 'Chat models',
		text: 'The models that Ollama serves to Open WebUI, with what is known about their export.',
		points: ['Keep version saves a fixed copy, such as v1, that later exports never replace.', 'Measure scores the exported model on a dataset of questions and answers.', 'Only an exported model has these two.']
	},
	'publish.unserved': {
		title: 'Exports not served',
		text: 'Exports whose chat model is not in Ollama any more, or was never added. They can be neither measured nor kept.'
	}
} satisfies Record<string, Topic>;

const operate = {
	'page.overview': {
		title: 'Overview',
		text: 'The state of the deployment: what runs, how much space it takes, and the switches for the whole of it.',
		points: ['Every button first shows what it will do and asks.', 'Recreate starts a service new from its image; its data stays.', 'Clean up removes stopped containers and unused networks, not your data.']
	},
	'overview.mode': {
		title: 'Online and offline',
		text: 'One switch for every service. Offline, nothing is downloaded, built or upgraded, and web search stays in the local network. Chats and training work in both.'
	},
	'overview.device': {
		title: 'GPU or CPU for chat',
		text: 'Where Ollama answers chats. On the CPU it is slower and leaves the GPU to training. Running chat services restart when you switch.'
	},
	'overview.services': {
		title: 'Services',
		text: 'The parts of the deployment. Off means switched off in Configuration; Stopped means that it can be started here.'
	},
	'page.config': {
		title: 'Configuration',
		text: 'Every setting with its explanation and its default. Changes wait at the bottom until you save them.',
		points: ['Save and apply restarts only the services that are named there. Save for later applies them with the next change.', 'A section is grey while its service is off: switch it on under General.', 'Search finds a setting in every section.']
	},
	'page.models': {
		title: 'Models',
		text: 'Every model of the deployment. Chat models are for Open WebUI, research models for training.',
		points: ['The same model comes in two forms: GGUF for chat, Safetensors for training.', 'To turn a trained model into a chat model, use Publish to Chat.']
	},
	'models.download': {
		title: 'Download a model',
		text: 'Choose what it is for, then type a part of its name or its address on Hugging Face.',
		points: ['Chat needs a GGUF repository and a quantization: Q4_K_M is a usual choice, higher numbers are larger and closer to the original.', 'Research needs a Safetensors repository.', 'Suggestions show the parameters and, for research, the size of the download; the list of quantizations shows the size of each file.', 'A model should fit into the GPU memory with some room to spare.']
	},
	'models.local': {
		title: 'Local model file or folder',
		text: 'Brings a model from the project folder of this computer into the deployment, or copies one out into a new folder below data/model-exports there.'
	},
	'models.list': {
		title: 'List of models',
		text: 'Origin tells where a model comes from: shipped with loaf, downloaded, imported or made by a training. A deleted default model returns with Restore default models.'
	},
	'page.secrets': {
		title: 'Secrets',
		text: 'The passwords and keys that loaf made for its services. The eye shows one for 30 seconds, and Activity notes who looked.',
		points: ['Encrypted secrets ask for the Luntu password first. Without it nobody can read them, not even from a copy of the database.', 'A replaced export password stays in the list below with the day it was created. Remove it when no export needs it any more.']
	},
	'page.images': {
		title: 'Images',
		text: 'The programs that the services start from. Build makes a missing one, Upgrade fetches a newer base, Version pins another release.',
		points: ['Building needs the internet: while loaf is offline, no image can be built.', 'A service has to be stopped before its image can be deleted.', 'Leftovers are parts of earlier builds that nothing uses.']
	},
	'images.setup': {
		title: 'From images to running services',
		text: 'Every service starts from an image, which loaf builds once on this computer. That needs the internet, so the deployment has to be online while it builds.',
		points: ['The blue button is always the next step.', 'Only images of services that are switched on are built.', 'After the build everything also works offline.']
	},
	'images.variants': {
		title: 'Variants of the MS-SWIFT worker',
		text: 'The worker trains, exports and generates datasets. cuda-slim is the small one for NVIDIA GPUs, cuda is built on the complete vLLM image, and cpu works without a GPU.',
		points: ['Switching to a variant that is built takes seconds and works offline. Another one is built first.', 'A variant that is not in use stays until you delete it.', 'Running jobs keep the variant that they started with.']
	},
	'images.options': {
		title: 'Options for building',
		text: 'No cache builds every part again, which takes longer and helps when a build is broken. APT sources are for the Open Terminal image only.'
	},
	'images.pins': {
		title: 'New image versions',
		text: 'Each loaf release pins the versions of the images that it was tested with. Your settings keep the versions of the release that first started this deployment, so after an upgrade loaf asks whether to adopt the new ones.',
		points: ['Adopt and rebuild saves the new versions like a setting, applies them and rebuilds the images; the services that use them restart.', 'Keep current leaves your versions until a release ships other ones. A version that you pinned yourself is never offered again; its row names the shipped one.', 'New pin in a row opens Version, where you adopt one image alone.']
	},
	'images.leftovers': {
		title: 'Leftovers',
		text: 'Images without a name and the build cache. Removing them frees disk space; the next build then takes longer.'
	},
	'page.volumes': {
		title: 'Volumes',
		text: 'Where chats, models, datasets and settings are stored. A volume can be deleted only while nothing uses it, and it does not come back: export first.'
	},
	'page.backups': {
		title: 'Exports and backups',
		text: 'An export is a folder with everything that you chose, for safety or to move to another computer. Restore puts its parts back.',
		points: ['Say first what it is for: Transfer holds what can be fetched again, Local data what was made here, Full backup both. Then check or clear single parts.', 'A padlock marks an encrypted export: open when a saved export password opens it, closed when you have to enter its password.', 'A restore replaces the current data of the chosen parts, but adds chat models. Services that use the data stop meanwhile.', 'Info shows what an export holds, and Verify checks its files.']
	},
	'page.activity': {
		title: 'Activity',
		text: 'Who did what: every command with its result, and in the second list the sign-ins and changes of accounts.',
		points: ['Click a command for its complete output.', 'The number in the sidebar counts the commands that run or wait.']
	},
	'page.about': {
		title: 'About',
		text: 'This guide, the architecture of a training, the dataset formats that Luntu reads, and the licenses of its parts.'
	}
} satisfies Record<string, Topic>;

export const GUIDE = [
	{ id: 'start', title: 'Find your way', topics: start },
	{ id: 'data', title: 'Data', topics: data },
	{ id: 'training', title: 'Train a model', topics: training },
	{ id: 'results', title: 'Checkpoints, jobs and evaluation', topics: results },
	{ id: 'publish', title: 'Publish to chat', topics: publish },
	{ id: 'system', title: 'Operate the deployment', topics: operate }
] as const;

export const TOPICS = { ...start, ...data, ...training, ...results, ...publish, ...operate };
export type TopicId = keyof typeof TOPICS;
export const isTopic = (id: string | null | undefined): id is TopicId => !!id && Object.hasOwn(TOPICS, id);

/** What a button with only a symbol does, wherever it is. */
export const SYMBOLS: Record<string, string> = {
	trash: 'Deletes this entry. Luntu asks first and says what goes and what stays.',
	pencil: 'Changes the name. Enter saves it, Escape keeps the old one.',
	repeat: 'Runs the same job again as a new one. The earlier result stays.',
	stop: 'Cancels the job. Luntu asks first.',
	copy: 'Copies the text to the clipboard.',
	eye: 'Shows the value for 30 seconds.',
	'eye-off': 'Hides the value again.',
	external: 'Opens the page of that service in a new tab.',
	grip: 'Drag it to move the step, or use the arrow keys.',
	sidebar: 'Hides the sidebar. The menu button brings it back.',
	menu: 'Shows the sidebar.'
};
